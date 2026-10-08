"""Policy -> modelled concentration -> exposure -> health -> scoped welfare.

External paired CTM/reduced-form runs are bound to an exact emission request.
The existing representative-month curve can supply research exposure only.
All functions are pure; absent evidence produces a stage-specific reason.
"""
from collections import defaultdict
from copy import deepcopy
import math

from .drafts import evaluation_window
from .economics import compare_costs
from .impact_contract import validate_assessment, number

STAGES = ('concentration', 'exposure', 'health', 'welfare')
LABELS = dict(concentration='배출 → 농도', exposure='농도 → 인구 노출',
              health='노출 → 건강', welfare='건강 → 편익·비용')
LIMITATIONS = [
    '조건부 시나리오 평가이며 실제 정책 인과효과 검증을 뜻하지 않습니다.',
    '범위는 제공한 수용 지역·인구·건강 결과에 한정됩니다. 전체 사회적 후생은 아닙니다.',
    '민감도 범위는 입력한 가정 조합의 최솟값·최댓값이며 신뢰구간이 아닙니다.',
    '국외 유입·회피행동·산업 및 일반균형 효과는 별도 정량 평가하지 않습니다.',
]


def model_request(calculation):
    """Export the exact policy, inventory identity and emission ledger for a model run."""
    if 'multi_species' in calculation['input']:
        from .multi_species import joint_model_request
        return joint_model_request(calculation)
    from .documents import fingerprint
    draft = calculation['input']
    physical = {k: deepcopy(v) for k, v in draft.items()
                if k not in ('assessment', 'acute_health', 'decision_support', 'decision_review', 'candidate_explorer', 'compound_comparison', 'name', 'input_note', 'example')}
    annual = draft.get('project_kind') == 'long_term'
    research = draft['workflow'] == 'research'
    period = 'representative_four_months' if research else '/'.join(evaluation_window(draft))
    ledger = []
    if not research:
        project = draft.get('project_kind') in ('long_term', 'short_term')
        unit = 'tonnes_per_calendar_year' if annual else 'tonnes_over_window' if project else 'tonnes_per_year_equivalent'
        suffix = 'tonnes' if project else 'tpy'
        for row in calculation.get('series', []) if annual else calculation['records']:
            ledger.append(dict(plan=row['plan'], region=row['region'],
                               period=row['period'] if annual else period,
                               reference=row[f'reference_emission_{suffix}'],
                               alternative=row[f'scenario_emission_{suffix}']))
        ledger.sort(key=lambda r: (r['plan'], r['period'], r['region']))
    else:
        unit = 'source_model_sector_reduction_fraction'
    request = dict(schema_version=1, policy=physical, versions=deepcopy(calculation['versions']),
                   emission_unit=unit, emissions=ledger, concentration_unit='ug_m3',
                   period_kind='annual_mean' if annual else 'representative_months' if research else 'window_mean',
                   periods=sorted({r['period'] for r in ledger}) if annual else [period],
                   plans=['A', 'B'] if draft['b_enabled'] else ['A'],
                   output_sign='alternative_minus_reference')
    request['request_hash'] = fingerprint(request)
    return request


def template_for(calculation):
    """Empty import scaffold, never an invented model result."""
    from .impact_contract import empty_assessment
    template = empty_assessment()
    if calculation['input']['workflow'] != 'research':
        template['response'] = dict(request_hash=model_request(calculation)['request_hash'],
            source='', model_id='', meteorology='', boundary='', validation_note='',
            concentration_unit='ug_m3', period_kind=model_request(calculation)['period_kind'],
            scope_note='', cases={'central': []})
    return template


def _unique(records, keys, label):
    mapped = {}
    for row in records:
        key = tuple(row[k] for k in keys)
        if key in mapped:
            raise ValueError(f'{label}: 중복된 지역·기간·대안·집단이 있습니다.')
        mapped[key] = row
    return mapped


def _stage(result, name, status, reason):
    result['stages'].append(dict(stage=name, label=LABELS[name], status=status, reason=reason))


def _concentration(calculation, config, request):
    if calculation['input']['workflow'] == 'research':
        if config['response'] is not None:
            raise ValueError('대표 4개월 연구 경로에는 외부 농도 결과를 덮어쓸 수 없습니다.')
        return {'central': [dict(plan=r['plan'], period=request['periods'][0], region=r['region'],
                                 reference_pm25=None, delta_pm25=r['delta_pm25'])
                            for r in calculation['records']]}, '기존 공개 모형의 대표 4개월·면적가중 농도 변화'
    response = config['response']
    if response is None:
        return None, '현재 계획의 농도모형 입력 기록에 대응하는 CTM/축약모형 결과가 필요합니다.'
    if response['request_hash'] != request['request_hash']:
        raise ValueError('농도 반응자료가 현재 정책·기간·배출량·자료 버전과 다릅니다. 농도모형 입력을 다시 내보내세요.')
    if response['period_kind'] != request['period_kind']:
        raise ValueError('농도 반응의 평균 기간과 계획의 평가기간 단위가 다릅니다.')
    if any(r[k] is None for r in request['emissions'] for k in ('reference', 'alternative')):
        raise ValueError('배출 기준 또는 대안에 결측이 있어 농도 반응을 연결할 수 없습니다.')
    baseline = None
    for records in response['cases'].values():
        mapped = _unique(records, ('plan', 'period', 'region'), '농도 결과')
        receptors = {r['region'] for r in records}
        allowed = {r['region'] for r in calculation['records']}
        expected = {(p, t, r) for p in request['plans'] for t in request['periods'] for r in receptors}
        if not receptors <= allowed or calculation['input']['region'] not in receptors or set(mapped) != expected:
            raise ValueError('농도 결과는 지원 지역에서 모든 대안·평가기간을 완전히 포함해야 합니다.')
        if baseline is not None and set(mapped) != baseline:
            raise ValueError('민감도 가정 조합마다 평가 지역·기간·대안이 같아야 합니다.')
        baseline = set(mapped)
        references = {}
        for row in records:
            key = (row['period'], row['region'])
            if key in references and references[key] != row['reference_pm25']:
                raise ValueError('A/B는 같은 기준농도를 공유해야 합니다.')
            references[key] = row['reference_pm25']
        # Identical emission packages must not acquire a spurious concentration effect.
        for plan in request['plans']:
            for period in request['periods']:
                emission = [r for r in request['emissions'] if r['plan'] == plan and r['period'] == period]
                if all(r['reference'] == r['alternative'] for r in emission):
                    if any(abs(r['delta_pm25']) > 1e-12 for r in records if r['plan'] == plan and r['period'] == period):
                        raise ValueError('배출 변화가 없는 계획에 농도 효과를 부여할 수 없습니다.')
        if request['plans'] == ['A', 'B']:
            for period in request['periods']:
                vectors = {p: [(r['region'], r['reference'], r['alternative']) for r in request['emissions']
                               if r['plan'] == p and r['period'] == period] for p in ('A', 'B')}
                if vectors['A'] == vectors['B']:
                    if any(mapped[('A', period, r)]['delta_pm25'] != mapped[('B', period, r)]['delta_pm25'] for r in receptors):
                        raise ValueError('동일한 A/B 배출 경로에는 동일한 농도 결과가 필요합니다.')
    return {k: deepcopy(response['cases'][k]) for k in sorted(response['cases'])}, '현재 배출 입력과 연결된 외부 모형 결과 · 출처의 타당성은 별도 검토 필요'


def _population(config, cases):
    population = config['population']['rows']
    indexed = _unique(population, ('period', 'region', 'group'), '인구')
    expected = {(r['period'], r['region']) for r in cases['central']}
    actual = {(r['period'], r['region']) for r in population}
    if actual != expected:
        raise ValueError('농도와 인구 자료의 지역·기간이 정확히 일치해야 합니다. 누락 인구는 0으로 처리하지 않습니다.')
    roster = {}
    by_region = defaultdict(list)
    for row in population:
        band = (row['age_min'], row['age_max'])
        if row['group'] in roster and roster[row['group']] != band:
            raise ValueError('같은 인구 집단의 연령 정의가 다릅니다.')
        roster[row['group']] = band
        by_region[(row['period'], row['region'])].append(row)
    for region_rows in by_region.values():
        if {r['group'] for r in region_rows} != set(roster):
            raise ValueError('지역·기간별 인구 집단을 모두 제공하세요. 실제 0명도 명시해야 합니다.')
        ordered = sorted(region_rows, key=lambda r: r['age_min'])
        if any(a['age_max'] >= b['age_min'] for a, b in zip(ordered, ordered[1:])):
            raise ValueError('인구 집단의 연령이 겹쳐 중복 집계됩니다.')
    return indexed, by_region


def _exposure(cases, by_region):
    detail, summaries = [], []
    for case, records in cases.items():
        totals = defaultdict(lambda: [0., 0.])
        for row in records:
            for pop in by_region[(row['period'], row['region'])]:
                amount = pop['population'] * row['delta_pm25']
                detail.append(dict(case=case, plan=row['plan'], period=row['period'], region=row['region'],
                                   group=pop['group'], population=pop['population'],
                                   delta_pm25=row['delta_pm25'], person_ug_m3=amount))
                for group in (pop['group'], '__all__'):
                    key = (row['plan'], row['period'], group)
                    totals[key][0] += pop['population']
                    totals[key][1] += amount
        for (plan, period, group), (population, amount) in totals.items():
            summaries.append(dict(case=case, plan=plan, period=period, group=group, population=population,
                                  person_ug_m3=amount, population_weighted_delta_pm25=amount / population if population else None))
    return detail, summaries


def _health(config, cases, population, exposure):
    health = config['health']
    if set(health['beta_per_ug_m3']) != set(cases):
        raise ValueError('역학계수와 농도 반응의 가정 조합 이름을 맞춰 주세요.')
    rates = _unique(health['baseline_rates'], ('period', 'region', 'group'), '기저 발생률')
    eligible = {}
    for key, pop in population.items():
        if pop['age_max'] < health['age_min'] or pop['age_min'] > health['age_max']:
            continue
        if pop['age_min'] < health['age_min'] or pop['age_max'] > health['age_max']:
            raise ValueError('인구 연령 구간이 역학연구 적용 연령을 걸칩니다. 인구를 분리해 주세요.')
        eligible[key] = pop
    if not eligible or set(rates) != set(eligible):
        raise ValueError('적용 연령의 모든 지역·기간·집단에 기준계획의 발생률이 필요합니다.')
    detail, sums = [], defaultdict(float)
    for row in exposure:
        key = (row['period'], row['region'], row['group'])
        if key not in eligible:
            continue
        beta = health['beta_per_ug_m3'][row['case']]
        exponent = beta * row['delta_pm25']  # Delta here is policy minus reference.
        if abs(exponent) > 50:
            raise ValueError('건강 함수의 적용 범위를 벗어난 농도·계수입니다.')
        avoided = row['population'] * rates[key]['per_100000_year'] / 100000 * -math.expm1(exponent)
        number(avoided, '회피 건강피해')
        detail.append(dict(case=row['case'], plan=row['plan'], period=row['period'], region=row['region'],
                           group=row['group'], endpoint=health['endpoint'], avoided_cases=avoided))
        sums[(row['case'], row['plan'], row['period'])] += avoided
    totals = [dict(case=c, plan=p, period=t, endpoint=health['endpoint'], avoided_cases=v)
              for (c, p, t), v in sums.items()]
    return detail, totals


def _welfare(calculation, config, cases, health_totals):
    draft, value = calculation['input'], config['valuation']
    health = config['health']
    if (health['endpoint_type'] == 'mortality') != (value['method'] == 'VSL'):
        raise ValueError('사망 결과는 VSL, 질병 결과는 COI 또는 WTP를 사용하세요.')
    if set(value['million_krw_per_case']) != set(cases):
        raise ValueError('가치평가와 농도 반응의 가정 조합 이름을 맞춰 주세요.')
    costs = {r['plan']: r for r in compare_costs(draft, calculation)}
    plans = ('A', 'B') if draft['b_enabled'] else ('A',)
    if any(p not in costs or not costs[p]['complete'] for p in plans):
        return [], '모든 활성 대안의 투자비·운영비·손실·절감액을 입력해야 합니다.'
    settings = draft['decision_support']['economics']
    if 'activity' in settings and settings['activity']['price_year'] != value['price_year']:
        return [], '실행량 비용과 건강편익의 가격 기준연도를 맞춰 주세요.'
    if 'representative' in settings:
        from .representative import resolve_costs
        if settings['representative']['price_year'] != value['price_year']:
            return [], '대표 비용과 건강편익의 가격 기준연도를 맞춰 주세요.'
        settings = resolve_costs(draft, calculation)
    rate = settings['discount_pct'] / 100
    from .ev_subsidies import has_fiscal_cost, GAP_FIELD, COMPARISON_NOTE
    fiscal = has_fiscal_cost(costs.values())
    results = []
    for case in cases:
        for plan in plans:
            rows = [r for r in health_totals if r['case'] == case and r['plan'] == plan]
            pv_health = sum(r['avoided_cases'] * value['million_krw_per_case'][case] /
                            (1 + rate) ** (int(r['period']) - draft['year'] + 1) for r in rows)
            amounts = settings['plans'][plan]
            factor = sum(1 / (1 + rate) ** y for y in range(1, draft['end_year'] - draft['year'] + 2))
            if 'activity' in settings:
                gross, savings = costs[plan]['gross_cost_pv'], costs[plan]['savings_pv']
            else:
                gross = amounts['investment'] + (amounts['operating'] + amounts['disruption']) * factor
                savings = amounts['savings'] * factor
            results.append(dict(case=case, plan=plan, health_benefit_pv_million_krw=pv_health,
                gross_cost_pv_million_krw=gross, savings_pv_million_krw=savings,
                net_benefit_pv_million_krw=pv_health + savings - gross,
                benefit_cost_ratio=(pv_health + savings) / gross if gross > 0 else None,
                price_year=value['price_year'], endpoint=health['endpoint']))
            if fiscal:
                results[-1].update({GAP_FIELD: pv_health + savings - gross,
                    'comparison_basis': 'benefit_minus_selected_cost_with_subsidy',
                    'cost_perspective': costs[plan].get('cost_perspective', 'resource'),
                    'net_benefit_pv_million_krw': None, 'benefit_cost_ratio': None})
    if fiscal:
        return results, COMPARISON_NOTE
    return results, '제공한 건강 결과·수용 지역과 직접 비용 범위의 순편익 · 비용 0이면 B/C 미산출'


def _sensitivity(result):
    envelopes = []
    metrics = [('exposure_totals', 'population_weighted_delta_pm25', ('plan', 'period', 'group')),
               ('health_totals', 'avoided_cases', ('plan', 'period')),
               ('welfare', 'net_benefit_pv_million_krw', ('plan',))]
    for section, metric, keys in metrics:
        grouped = defaultdict(list)
        for row in result[section]:
            if row[metric] is not None:
                grouped[tuple(row[k] for k in keys)].append(row[metric])
        for key, values in grouped.items():
            envelopes.append(dict(stage=section, metric=metric, **dict(zip(keys, key)),
                                  minimum=min(values), maximum=max(values), case_count=len(values)))
    result['sensitivity'] = envelopes
    paired = defaultdict(dict)
    for row in result['welfare']:
        if row['net_benefit_pv_million_krw'] is not None:
            paired[row['case']][row['plan']] = row['net_benefit_pv_million_krw']
    differences = [p['B'] - p['A'] for p in paired.values() if set(p) == {'A', 'B'}]
    result['ranking'] = ('not_assessed' if len(differences) < 2 else
                         'B_higher_in_all_cases' if min(differences) > 0 else
                         'A_higher_in_all_cases' if max(differences) < 0 else 'not_robust')


def evaluate_impact(calculation):
    config = validate_assessment(calculation['input']['assessment'])
    representative = 'representative' in config
    if representative:
        from .representative import resolve_assessment
        config = resolve_assessment(calculation)
    request = model_request(calculation)
    result = dict(schema_version=1, request_hash=request['request_hash'], stages=[], concentration=[],
                  exposure=[], exposure_totals=[], health=[], health_totals=[], welfare=[], sensitivity=[],
                  ranking='not_assessed', policy_effect_validated=False, limitations=list(LIMITATIONS))
    if representative:
        from .representative import NOTICE
        result['limitations'].insert(0, NOTICE)
        result['limitations'].insert(1, '평가 인구는 수정 가능한 65세 이상 인구 가정입니다. 실제 지역의 총 건강피해로 해석하지 마세요.')
    if representative:
        # Built only from the validated delta ledger. Absolute CAPSS totals may
        # be missing in unaffected sectors; they are not needed by this stated
        # difference-only assumption and must never be imputed to zero.
        cases = deepcopy(config['response']['cases']) if config['response'] else None
        reason = '참고 배출규모에 대한 선형 반응 가정'
    else:
        cases, reason = _concentration(calculation, config, request)
    _stage(result, 'concentration', 'calculated' if cases else 'missing', reason)
    if representative:
        result['stages'][-1]['reason'] = ('선택 지역의 평균 배출률 변화 × 참고 반응계수 · 실증 정책모형 아님' if cases else '감축량이 결측이거나 농도 가정 범위를 벗어났습니다. 입력값을 확인해 주세요.')
    if cases:
        result['concentration'] = [dict(case=case, **row) for case, rows in cases.items() for row in rows]
    if not cases or config['population'] is None:
        _stage(result, 'exposure', 'missing', '대응하는 농도 변화와 지역·기간·집단별 인구가 필요합니다.')
    else:
        population, by_region = _population(config, cases)
        if any(r['group'] == '__all__' for r in population.values()):
            raise ValueError('__all__은 전체 합계용으로 예약된 집단 이름입니다.')
        result['exposure'], result['exposure_totals'] = _exposure(cases, by_region)
        _stage(result, 'exposure', 'calculated', '지역 내 동일 농도 가정 · 입력한 인구 범위의 가중 평균과 인구×농도 변화')
    if not result['exposure'] or config['health'] is None:
        _stage(result, 'health', 'missing', '노출 결과·역학계수·기준계획의 연령별 기저 발생률이 필요합니다.')
    elif request['period_kind'] != 'annual_mean':
        _stage(result, 'health', 'unsupported', '연간 건강 함수는 완전한 연평균 장기 계획에만 적용합니다. 대표 4개월·단기 평균을 연간으로 환산하지 않습니다.')
    else:
        result['health'], result['health_totals'] = _health(config, cases, population, result['exposure'])
        _stage(result, 'health', 'calculated', '단일 건강 결과의 연간 정상상태 추정 · 발현 지연·생존 코호트 변화 미반영')
    if not result['health_totals'] or config['valuation'] is None:
        _stage(result, 'welfare', 'missing', '연간 건강 결과·건당 가치·동일 가격연도의 직접 비용이 필요합니다.')
    else:
        result['welfare'], reason = _welfare(calculation, config, cases, result['health_totals'])
        _stage(result, 'welfare', 'calculated' if result['welfare'] else 'missing', reason)
    _sensitivity(result)
    return result


def validate_saved_impact(calculation):
    """Reproduce from the frozen ledger, never fetch data while opening a plan."""
    from .documents import fingerprint
    if 'assessment' not in calculation['input']:
        if 'impact' in calculation or 'impact_hash' in calculation:
            raise ValueError('통합평가 입력 없이 결과가 저장되어 있습니다.')
        return
    expected = evaluate_impact(calculation)
    if calculation.get('impact') != expected or calculation.get('impact_hash') != fingerprint(expected):
        raise ValueError('통합평가 결과가 저장된 입력·배출·농도 기록과 일치하지 않습니다.')
