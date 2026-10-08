"""Bounded compound NOx mass evidence and paired assumption sensitivity."""
from copy import deepcopy
from datetime import date, timedelta
import calendar
import math

import numpy as np
import pandas as pd

from clicomap.scenarios.assessment import ReferencePathway
from clicomap.scenarios.regional import PolicyScenario, POLICY_SECTORS
from clicomap.scenarios.policy_schedule import is_operating
from .drafts import active_reference, evaluation_window

VERSION = 'compound_nox_ab_v1'
VARIABLES = ('participation', 'compliance', 'efficiency', 'activity', 'cost')
KEYS = ('vehicle', 'industry', 'shared')
CONDITIONS = [
    '복합 NOx 비교는 선택 시군구의 차량 운행제한과 사업장 임시 제한을 추가 대책 없는 기준과 비교합니다.',
    '도로이동과 산업 3개 부문의 감축 질량만 합산합니다. 이 합산은 농도 반응이나 비선형 대기화학의 합산을 뜻하지 않습니다.',
    '연간 CAPSS 재고를 365/366일로 균등 배분합니다. 지역·차종·시설의 실측 일별 활동 프로필은 아직 연결하지 않았습니다.',
    '비용은 입력한 공공 집행비입니다. 고정비는 1회, 일 운영비는 예정 시행일수에 곱하고 공통 운영일은 두 정책의 날짜 합집합으로 셉니다.',
    '민감도는 A/B에 동일한 상대 배율을 적용합니다. 차량 준수율과 사업장 효율은 각각의 기존 정책 식에만 적용하며 상한은 100%입니다. 적용값과 포화를 표시합니다.',
    '참여·시행강도 변화에 정책별 변동 집행비가 비례한다고 가정합니다. 고정·공통 비용은 그대로이며 준수율·효율·활동량 변화는 계획 집행비를 바꾸지 않습니다.',
    '사업장 제한 비율은 가동량 감소 강도입니다. 시설 수나 시설 참여율로 해석하지 않습니다.',
    '미입력 비용은 0으로 채우지 않습니다. 민간 중단손실·건강편익·절감액은 공공 집행비 범위 밖이며 단기 할인은 적용하지 않습니다.',
    '낮음·기준·높음과 임계점은 입력 가정의 민감도입니다. 확률·예측 신뢰구간이나 실제 정책효과 검증이 아닙니다.',
]


def defaults(draft):
    return dict(version=VERSION, price_year=draft['year'],
        source='사용자 상대 배율 가정 · 정책효과 실측 자료 미연결',
        costs={p: {k: dict(fixed=None, daily=None, source='') for k in KEYS} for p in ('A', 'B')},
        ranges={v: ([.9, 1., 1.1] if v == 'activity' else [.8, 1., 1.2]) for v in VARIABLES})


def _number(value, label, maximum):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
        raise ValueError(f'{label}: 0~{maximum:g} 범위의 유한한 숫자가 필요합니다.')


def validate_compound_comparison(draft):
    spec = draft['compound_comparison']
    if not isinstance(spec, dict) or set(spec) != {'version', 'price_year', 'source', 'costs', 'ranges'} or spec['version'] != VERSION:
        raise ValueError('복합 NOx 비교 입력의 버전을 확인하세요.')
    if (draft.get('project_kind') != 'short_term' or draft['workflow'] != 'emissions'
            or draft['pollutant'] != 'NOx' or not draft['b_enabled'] or active_reference(draft)
            or draft['reference_mode'] != 'none' or 'road_comparison' in draft):
        raise ValueError('복합 비교는 단기·NOx·A/B·추가 대책 없음에서 사용하세요. 도로이동 전용 분석은 먼저 꺼 주세요.')
    if type(spec['price_year']) is not int or not 2000 <= spec['price_year'] <= 2100:
        raise ValueError('비용 가격연도를 확인하세요.')
    if not isinstance(spec['source'], str) or not 1 <= len(spec['source'].strip()) <= 2000:
        raise ValueError('민감도 범위의 근거·가정을 입력하세요.')
    for plan in ('A', 'B'):
        records = draft['plans'][plan]
        if len(records) != 2 or {r['policy_type'] for r in records} != {'vehicle_restriction', 'industrial_control'}:
            raise ValueError('A/B 각각 차량 운행제한 1개와 사업장 임시 제한 1개를 등록하세요.')
        for r in records:
            PolicyScenario(**r).validate([draft['region']])
            if (list(r['targets']) != [draft['region']] or r.get('effect_mode', 'persistent') != 'temporary'
                    or r.get('input_basis', 'detailed') not in ('detailed', 'policy_action_v1')
                    or (r.get('pollutants') is not None and 'NOx' not in r['pollutants'])):
                raise ValueError('모든 정책을 선택 시군구의 NOx 임시 제한으로 구성하세요.')
    if not isinstance(spec['ranges'], dict) or set(spec['ranges']) != set(VARIABLES):
        raise ValueError('참여·차량 준수·사업장 효율·활동·비용의 공통 범위를 입력하세요.')
    for values in spec['ranges'].values():
        if not isinstance(values, list) or len(values) != 3:
            raise ValueError('배율은 낮음·기준·높음 세 값이 필요합니다.')
        for value in values:
            _number(value, '상대 배율', 3.)
        if values != sorted(values) or values[1] != 1.:
            raise ValueError('배율은 낮음 ≤ 기준 1 ≤ 높음으로 입력하세요.')
    if not isinstance(spec['costs'], dict) or set(spec['costs']) != {'A', 'B'}:
        raise ValueError('A/B 비용 근거가 모두 필요합니다.')
    for entries in spec['costs'].values():
        if not isinstance(entries, dict) or set(entries) != set(KEYS):
            raise ValueError('차량·사업장·공통 비용을 구분해 입력하세요.')
        for entry in entries.values():
            if not isinstance(entry, dict) or set(entry) != {'fixed', 'daily', 'source'}:
                raise ValueError('고정비·일 운영비·출처를 확인하세요.')
            for key in ('fixed', 'daily'):
                if entry[key] is not None:
                    _number(entry[key], '공공 집행비(백만원)', 1e9)
            if not isinstance(entry['source'], str) or len(entry['source']) > 2000:
                raise ValueError('비용 근거는 2,000자 이내로 입력하세요.')
            if any(entry[k] is not None for k in ('fixed', 'daily')) and not entry['source'].strip():
                raise ValueError('입력한 비용의 근거를 적어 주세요. 0원도 제외·무상 가정을 설명하세요.')


def _inventory(draft, capss):
    required = {'sector', 'sgg_code', 'year', 'nox_tpy'}
    if not required <= set(capss):
        raise ValueError('선택 지역·연도·부문별 NOx 배출자료가 필요합니다.')
    rows = capss.loc[capss.sgg_code.eq(draft['region']) & capss.year.eq(draft['base_year'])]
    sectors = [*POLICY_SECTORS['vehicle_restriction'], *POLICY_SECTORS['industrial_control']]
    selected = rows.loc[rows.sector.isin(sectors)]
    if (set(selected.sector) != set(sectors) or selected.sector.duplicated().any()
            or selected.nox_tpy.isna().any() or not np.isfinite(selected.nox_tpy).all() or selected.nox_tpy.lt(0).any()):
        raise ValueError('도로이동과 산업 3개 부문의 완전한 NOx 재고가 필요합니다. 누락 부문을 0으로 채우지 않습니다.')
    return [dict(sector=s, inventory_tpy=float(selected.set_index('sector').loc[s, 'nox_tpy'])) for s in sectors]


def _preferred(a, b, smaller=False):
    if a is None or b is None:
        return 'incomplete'
    if math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-10):
        return 'tie'
    return ('A' if a < b else 'B') if smaller else ('A' if a > b else 'B')


def _analysis(draft, inventory):
    spec = draft['compound_comparison']
    start, end = map(date.fromisoformat, evaluation_window(draft))
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    pathway = ReferencePathway(draft['activity'], draft['factor'])
    stock = {r['sector']: r['inventory_tpy'] for r in inventory}
    policies, evidence, cost_rows = {}, [], []
    for plan in ('A', 'B'):
        policies[plan] = {}
        for raw in draft['plans'][plan]:
            key = 'vehicle' if raw['policy_type'] == 'vehicle_restriction' else 'industry'
            p = PolicyScenario(**raw)
            sectors = POLICY_SECTORS[p.policy_type]
            amount = math.fsum(stock[s] for s in sectors)
            daily = [dict(date=day.isoformat(), annual_fraction=1 / (366 if calendar.isleap(day.year) else 365),
                          pathway_factor=pathway.multiplier(draft['base_year'], day.year), effective_fraction=p.fraction(day)) for day in days]
            reduction = math.fsum(amount * r['annual_fraction'] * r['pathway_factor'] * r['effective_fraction'] for r in daily)
            dates = [day.isoformat() for day in days if is_operating(p, day)]
            policies[plan][key] = (p, amount, daily, dates)
            evidence.append(dict(plan=plan, key=key, policy_type=p.policy_type, source_sectors=sectors,
                inventory_tpy=amount, scheduled_dates=dates, scheduled_days=len(dates), reduction_tonnes=reduction,
                policy=deepcopy(raw), daily=daily, assumption_note=p.assumption_note,
                formula_note='Σ 부문별 연간 재고 × 연 활동·배출계수 경로 × 1/(365 또는 366) × 날짜별 정책 유효 비율'))
        for key in KEYS:
            entry = spec['costs'][plan][key]
            scheduled = (set(policies[plan]['vehicle'][3]) | set(policies[plan]['industry'][3])) if key == 'shared' else set(policies[plan][key][3])
            complete = entry['fixed'] is not None and entry['daily'] is not None
            variable = None if entry['daily'] is None else entry['daily'] * len(scheduled)
            cost_rows.append(dict(plan=plan, key=key, **deepcopy(entry), days=len(scheduled), variable=variable,
                total=entry['fixed'] + variable if complete else None, complete=complete))

    def evaluate(factors):
        outcomes = {}
        applied = []
        for plan in ('A', 'B'):
            reductions = []
            amounts = []
            for key, (p, stock_amount, daily, dates) in policies[plan].items():
                participation = min(100., p.reduction_pct * factors['participation'])
                compliance = min(1., p.compliance_fraction * factors['compliance']) if key == 'vehicle' else p.compliance_fraction
                efficiency = min(1., p.efficiency * factors['efficiency']) if key == 'industry' else p.efficiency
                ratio_effect = ((participation / p.reduction_pct if p.reduction_pct else 1.)
                    * (compliance / p.compliance_fraction if p.compliance_fraction else 1.)
                    * (efficiency / p.efficiency if p.efficiency else 1.))
                reductions.append(math.fsum(stock_amount * row['annual_fraction'] * row['pathway_factor']
                    * row['effective_fraction'] * ratio_effect * factors['activity'] for row in daily))
                applied.append(dict(plan=plan, key=key, reduction_pct=participation, compliance_fraction=compliance, efficiency=efficiency,
                    participation_capped=p.reduction_pct * factors['participation'] > 100.,
                    compliance_capped=key == 'vehicle' and p.compliance_fraction * factors['compliance'] > 1.,
                    efficiency_capped=key == 'industry' and p.efficiency * factors['efficiency'] > 1.))
                cost = next(r for r in cost_rows if r['plan'] == plan and r['key'] == key)
                ratio = participation / p.reduction_pct if p.reduction_pct else 1.
                amounts.append(None if not cost['complete'] else cost['fixed'] + cost['variable'] * ratio)
            shared = next(r for r in cost_rows if r['plan'] == plan and r['key'] == 'shared')
            amounts.append(shared['total'])
            reduction = math.fsum(reductions)
            total = None if any(v is None for v in amounts) else math.fsum(amounts) * factors['cost']
            outcomes[plan] = dict(reduction_tonnes=reduction, cost_million_krw=total,
                cost_per_tonne=total / reduction if total is not None and reduction > 0 else None,
                cost_complete=total is not None)
        return dict(assumptions=deepcopy(factors), plans=outcomes, applied=applied,
                    preferred_reduction=_preferred(outcomes['A']['reduction_tonnes'], outcomes['B']['reduction_tonnes']),
                    preferred_cost_effectiveness=_preferred(outcomes['A']['cost_per_tonne'], outcomes['B']['cost_per_tonne'], True))

    cases = [dict(case=case, **evaluate({v: spec['ranges'][v][i] for v in VARIABLES}))
             for i, case in enumerate(('low', 'base', 'high'))]
    chart, thresholds = [], []
    for variable in VARIABLES:
        low, _, high = spec['ranges'][variable]
        knots = {low, 1., high}
        if variable in ('participation', 'compliance', 'efficiency'):
            for items in policies.values():
                for key, (p, *_) in items.items():
                    if variable == 'compliance' and key != 'vehicle' or variable == 'efficiency' and key != 'industry':
                        continue
                    divisor = p.reduction_pct / 100 if variable == 'participation' else p.compliance_fraction if variable == 'compliance' else p.efficiency
                    if divisor and low <= 1 / divisor <= high:
                        knots.add(1 / divisor)
        points = sorted(knots | set(np.linspace(low, high, 21).tolist()))
        def at(value):
            return evaluate({v: value if v == variable else 1. for v in VARIABLES})
        for value in points:
            for plan, result in at(value)['plans'].items():
                chart.append(dict(variable=variable, factor=float(value), plan=plan, **result))
        for metric in ('reduction_tonnes', 'cost_per_tonne'):
            roots, intervals, incomplete = [], [], False
            def delta(value):
                rows = at(value)['plans']
                if metric == 'reduction_tonnes':
                    return rows['B'][metric] - rows['A'][metric]
                a, b = rows['A'], rows['B']
                if a[metric] is None or b[metric] is None:
                    return None
                # Cross multiplication gives a quadratic within each clipping segment.
                return b['cost_million_krw'] * a['reduction_tonnes'] - a['cost_million_krw'] * b['reduction_tonnes']
            knots_sorted = sorted(knots)
            segments = list(zip(knots_sorted, knots_sorted[1:])) or [(low, high)]
            for left, right in segments:
                values = [delta(x) for x in (left, (left + right) / 2, right)]
                if any(v is None for v in values):
                    incomplete = True
                    # No ratio at zero reduction: retain valid interior segment for roots.
                    epsilon = (right - left) * 1e-8
                    if epsilon:
                        left, right = left + epsilon, right - epsilon
                        values = [delta(x) for x in (left, (left + right) / 2, right)]
                    if any(v is None for v in values):
                        continue
                scale = max(1., *(abs(v) for v in values))
                normalized = [v / scale for v in values]
                if all(abs(v) <= 1e-10 for v in normalized):
                    intervals.append([left, right])
                    continue
                for x, val in zip((left, (left + right) / 2, right), normalized):
                    if abs(val) <= 1e-10:
                        roots.append(x)
                # Fit over unit interval to avoid ill-conditioning in narrow ranges.
                c = normalized[0]
                a = 2 * (normalized[2] + normalized[0] - 2 * normalized[1])
                b = normalized[2] - c - a
                candidates = np.roots([a, b, c] if abs(a) > 1e-12 else [b, c]) if abs(a) > 1e-12 or abs(b) > 1e-12 else []
                for root in candidates:
                    if abs(np.imag(root)) < 1e-8 and -1e-9 <= np.real(root) <= 1 + 1e-9:
                        x = left + min(1., max(0., float(np.real(root)))) * (right - left)
                        roots.append(x)
            roots = sorted({round(v, 10) for v in roots})
            partition = sorted(set([low, high, *knots, *roots]))
            valid = [at(x) for x in sorted(set(points) | {(a + b) / 2 for a, b in zip(partition, partition[1:])})]
            field = 'preferred_reduction' if metric == 'reduction_tonnes' else 'preferred_cost_effectiveness'
            choices = {r[field] for r in valid}
            status = ('all_tied' if choices == {'tie'} else 'crossing' if roots or intervals
                      else 'incomplete' if incomplete else 'no_crossing')
            thresholds.append(dict(variable=variable, metric=metric, status=status, values=roots,
                equality_intervals=intervals, ranking_reverses={'A', 'B'} <= choices,
                incomplete_at_zero_or_missing=incomplete, range=[low, high]))
    return dict(version=VERSION, region=draft['region'], pollutant='NOx', start=start.isoformat(), end=end.isoformat(),
        price_year=spec['price_year'], inventory=deepcopy(inventory), policy_evidence=evidence, cost_evidence=cost_rows,
        cases=cases, chart=chart, break_even=thresholds, conditions=list(CONDITIONS),
        interpretation='assumption_sensitivity_not_probability_interval', policy_effect_validated=False)


def analyze_compound_comparison(draft, capss):
    validate_compound_comparison(draft)
    return _analysis(draft, _inventory(draft, capss))


def validate_saved_analysis(calculation):
    from .documents import fingerprint
    draft = calculation['input']
    if 'compound_comparison' not in draft:
        if 'compound_analysis' in calculation or 'compound_analysis_hash' in calculation:
            raise ValueError('복합 분석 결과에 대응하는 입력이 없습니다.')
        return
    validate_compound_comparison(draft)
    analysis = calculation.get('compound_analysis')
    if not isinstance(analysis, dict) or calculation.get('compound_analysis_hash') != fingerprint(analysis):
        raise ValueError('복합 분석 결과와 저장된 기록이 일치하지 않습니다.')
    try:
        rows = analysis['inventory']
        frame = pd.DataFrame([dict(sgg_code=draft['region'], year=draft['base_year'], sector=r['sector'], nox_tpy=r['inventory_tpy']) for r in rows])
        rebuilt = analyze_compound_comparison(draft, frame)
        if fingerprint(rebuilt) != fingerprint(analysis):
            raise ValueError('복합 근거·민감도 결과가 저장된 입력 식과 다릅니다.')
        base = next(r for r in analysis['cases'] if r['case'] == 'base')['plans']
        for plan in ('A', 'B'):
            row = next(r for r in calculation['records'] if r['plan'] == plan and r['region'] == draft['region'])
            if not math.isclose(row['reduction_tonnes'], base[plan]['reduction_tonnes'], rel_tol=1e-10, abs_tol=1e-10):
                raise ValueError('복합 감축 근거 합계와 본 계산 결과가 다릅니다.')
    except (KeyError, TypeError, StopIteration, AttributeError) as exc:
        raise ValueError('복합 분석 저장 형식을 확인하세요.') from exc
