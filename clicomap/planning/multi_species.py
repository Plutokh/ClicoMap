"""One-region daily mass ledger with explicit species-specific policy evidence.

No chemical response, fitted coefficients or empirical validation is supplied.
One action remains one action; its nine effects do not create nine policy costs.
"""
from copy import deepcopy
from datetime import date
import math
import json
import pandas as pd

from clicomap.scenarios.emission_inventory import SPECIES, complete_inventory, inventory_long
from clicomap.scenarios.regional import PolicyScenario, POLICY_SECTORS
from clicomap.scenarios.assessment import ReferencePathway, _validate_package
from clicomap.scenarios.policy_schedule import schedule_fraction, is_operating
from .drafts import active_reference, evaluation_window
from .documents import fingerprint
from .policy_actions import no_industrial_target

VERSION = 'multi_species_daily_mass_v1'
CONDITIONS = [
    '선택 시군구의 배출 질량 비교입니다. 외부 유입·지역 간 이동·대기화학·PM2.5 농도는 계산하지 않습니다.',
    '물질별 대상 배출 비중과 추가 제어 효율은 입력 근거에 따른 가정입니다. 차량 대수·시설 수 비율은 배출 비중의 실측값이 아닙니다.',
    '정책 강도 × 물질별 대상 배출 비중 × 물질별 추가 제어 효율 × 일정·시간·준수·활동 계수를 적용합니다. 기존 대상 비율·효율은 물질별 값으로 대체합니다.',
    '부문별 평일·주말·명시한 공휴일·월별 활동을 전체 연도에서 정규화합니다. 평가기간만 다시 정규화하지 않으며 시간대 활동 비중은 정책 일정에서 별도로 적용합니다.',
    '물질 미평가·자료 누락은 감축 0이 아닙니다. 영향 없음은 명시한 근거가 있을 때만 0으로 계산합니다.',
    'TSP·PM10·PM2.5·BC는 포괄·중첩될 수 있는 분류입니다. 서로 더하거나 서로 다른 물질의 톤수를 합산해 종합 감축량을 만들지 않습니다.',
    '농도모형 전달 자료는 여러 물질을 함께 담은 배출 원장입니다. 화학종 배분·격자·시간 배분·기상·경계조건과 독립 검증이 추가로 필요합니다.',
]


def default_activity():
    return dict(weekday=1., weekend=1., holiday=1., monthly=[1.] * 12,
                holidays=[], source='균등 배분 가정 · 지역 실측 활동 자료 미연결')


def default_profile(record, primary):
    p = PolicyScenario(**record)
    species = {s: dict(status='unassessed', emission_share=None, control_efficiency=None, source='') for s in SPECIES}
    if p.pollutants is None or primary in p.pollutants:
        species[primary] = dict(status='estimated', emission_share=float(p.eligible_fraction),
            control_efficiency=float(p.efficiency), source='기존 대상 비율·효율을 배출 비중으로 간주한 가정 · 실측 효과 미검증')
    return dict(policy_hash=fingerprint(record), species=species)


def defaults(draft):
    sectors = sorted({s for records in draft['plans'].values() for r in records for s in POLICY_SECTORS[r['policy_type']]})
    return dict(version=VERSION, overlap='reject',
        profiles={plan: [default_profile(r, draft['pollutant']) for r in records] for plan, records in draft['plans'].items()},
        activity={s: default_activity() for s in sectors})


def sync_profiles(draft, previous):
    """Carry evidence only for exactly unchanged policies, including reordering."""
    result = defaults(draft)
    result['overlap'] = previous.get('overlap', 'reject')
    for plan, profiles in result['profiles'].items():
        available = {p['policy_hash']: p for p in previous.get('profiles', {}).get(plan, [])}
        for i, profile in enumerate(profiles):
            if profile['policy_hash'] in available:
                profiles[i] = deepcopy(available[profile['policy_hash']])
    result['activity'].update(deepcopy(previous.get('activity', {})))
    return result


def _number(value, maximum=1.):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
        raise ValueError('비중·효율·활동 가중치는 범위 안의 유한한 숫자로 입력하세요.')


def _text(value, required=False):
    if not isinstance(value, str) or len(value) > 2000 or (required and not value.strip()):
        raise ValueError('물질별 계수와 영향 없음 판단에는 2,000자 이내의 출처·가정이 필요합니다.')


def validate_config(draft):
    config = draft['multi_species']
    if not isinstance(config, dict) or set(config) != {'version', 'overlap', 'profiles', 'activity'} or config['version'] != VERSION:
        raise ValueError('다물질 배출 원장의 입력 버전을 확인하세요.')
    if draft.get('project_kind') != 'short_term' or draft['workflow'] != 'emissions':
        raise ValueError('다물질 원장은 한 시군구의 최대 30일 단기 대응에서 사용하세요.')
    if 'road_comparison' in draft or 'compound_comparison' in draft:
        raise ValueError('다물질 원장과 기존 NOx 전용 민감도 분석은 계산 가정이 다릅니다. 전용 분석을 먼저 끄세요.')
    if 'assessment' in draft:
        raise ValueError('다물질 정책의 농도·건강 효과는 아직 연결하지 않았습니다. 통합평가를 끄고 공동 배출 원장을 사용하세요.')
    if config['overlap'] not in ('reject', 'sequential_assumption'):
        raise ValueError('중복 배출원 처리 방식을 확인하세요.')
    if not isinstance(config['profiles'], dict) or set(config['profiles']) != {'reference', 'A', 'B'}:
        raise ValueError('기준/A/B의 물질별 근거표가 필요합니다.')
    for plan, records in draft['plans'].items():
        profiles = config['profiles'][plan]
        if not isinstance(profiles, list) or len(profiles) != len(records) or len(records) > 10:
            raise ValueError('각 안은 최대 10개 조치이며 모든 조치의 물질별 근거가 필요합니다.')
        for record, profile in zip(records, profiles):
            p = PolicyScenario(**record)
            if list(p.targets) != [draft['region']] or p.input_basis not in ('detailed', 'policy_action_v1'):
                raise ValueError('다물질 원장은 선택 시군구의 실제 조치 입력에서 사용하세요. 목표·전면중단 입력은 기존 계산을 사용하세요.')
            if not isinstance(profile, dict) or set(profile) != {'policy_hash', 'species'} or profile['policy_hash'] != fingerprint(record):
                raise ValueError('정책이 바뀌었습니다. 물질별 근거표를 다시 확인하세요.')
            if not isinstance(profile['species'], dict) or set(profile['species']) != set(SPECIES):
                raise ValueError('CAPSS 9종 각각의 평가 상태가 필요합니다.')
            for entry in profile['species'].values():
                if not isinstance(entry, dict) or set(entry) != {'status', 'emission_share', 'control_efficiency', 'source'} or entry['status'] not in ('estimated', 'unaffected', 'unassessed'):
                    raise ValueError('물질별 상태는 계수 입력·영향 없음·미평가로 구분하세요.')
                _text(entry['source'], entry['status'] != 'unassessed')
                if entry['status'] == 'estimated':
                    _number(entry['emission_share']); _number(entry['control_efficiency'])
                elif entry['emission_share'] is not None or entry['control_efficiency'] is not None:
                    raise ValueError('미평가·영향 없음에는 추정 계수를 붙이지 마세요.')
    if not isinstance(config['activity'], dict) or len(config['activity']) > 25:
        raise ValueError('부문별 활동 프로필을 확인하세요.')
    required = {s for records in draft['plans'].values() for r in records for s in POLICY_SECTORS[r['policy_type']]}
    if not required <= set(config['activity']):
        raise ValueError('정책에 해당하는 부문의 활동 프로필이 누락되었습니다.')
    for sector, p in config['activity'].items():
        if not isinstance(sector, str) or not isinstance(p, dict) or set(p) != {'weekday', 'weekend', 'holiday', 'monthly', 'holidays', 'source'}:
            raise ValueError('활동 프로필의 형식을 확인하세요.')
        for k in ('weekday', 'weekend', 'holiday'):
            _number(p[k], 100.)
        if not isinstance(p['monthly'], list) or len(p['monthly']) != 12:
            raise ValueError('1~12월 활동 가중치를 모두 입력하세요.')
        for value in p['monthly']:
            _number(value, 100.)
        if not isinstance(p['holidays'], list) or len(p['holidays']) > 366 or len(set(p['holidays'])) != len(p['holidays']):
            raise ValueError('공휴일 목록의 크기·중복을 확인하세요.')
        for value in p['holidays']:
            if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
                raise ValueError('공휴일은 YYYY-MM-DD로 명시하세요.')
        _text(p['source'], True)
        start, end = evaluation_window(draft)
        for year in range(int(start[:4]), int(end[:4]) + 1):
            annual_weights(year, p)


def annual_weights(year, profile):
    days = pd.date_range(f'{year}-01-01', f'{year}-12-31')
    holidays = set(profile['holidays'])
    values = [profile['monthly'][d.month - 1] * profile['holiday' if str(d.date()) in holidays
                 else 'weekend' if d.weekday() >= 5 else 'weekday'] for d in days]
    weights = pd.Series(values, index=days, dtype=float)
    if not math.isfinite(weights.sum()) or weights.sum() <= 0:
        raise ValueError('전체 연도의 활동 가중치 합은 0보다 커야 합니다.')
    return weights / weights.sum()


def check_policy_inventory(draft, capss):
    """Common Cartesian completeness check for every active primary policy."""
    packages = [active_reference(draft), draft['plans']['A'], *([draft['plans']['B']] if draft['b_enabled'] else [])]
    if not any(packages):
        return
    if not {'year', 'sgg_code', 'sector'} <= set(capss):
        raise ValueError('지역·연도·부문별 배출량 자료가 필요합니다.')
    stock = capss.loc[capss.year.eq(draft['base_year'])]
    days = pd.date_range(*evaluation_window(draft))
    for plan in ('reference', 'A', 'B'):
        if (plan == 'reference' and not active_reference(draft)) or (plan == 'B' and not draft['b_enabled']):
            continue
        for i, record in enumerate(draft['plans'][plan]):
            if no_industrial_target(record):
                continue
            p = PolicyScenario(**record)
            if p.input_basis not in ('detailed', 'policy_action_v1'):
                continue  # Cohort shutdowns have their own inventory validator.
            if not any((p.reduction_pct * schedule_fraction(p, d) if 'multi_species' in draft else p.fraction(d)) > 0 for d in days):
                continue
            entry = draft.get('multi_species', {}).get('profiles', {}).get(plan, [{}] * len(draft['plans'][plan]))[i].get('species', {}).get(draft['pollutant'])
            if entry and entry['status'] == 'unaffected':
                continue
            if not entry and p.pollutants is not None and draft['pollutant'] not in p.pollutants:
                continue
            if not complete_inventory(stock, p.targets, POLICY_SECTORS[p.policy_type], SPECIES[draft['pollutant']]):
                gaps = [f'{target} / {sector}' for target in p.targets for sector in POLICY_SECTORS[p.policy_type]
                        if not complete_inventory(stock, [target], [sector], SPECIES[draft['pollutant']])]
                raise ValueError('선택 대상의 모든 해당 부문에 완전한 배출량 자료가 필요합니다. '
                    + f'{draft["base_year"]}년 {draft["pollutant"]} 확인 대상: ' + ', '.join(gaps)
                    + '. 누락 부문·물질을 0으로 채우지 않습니다.')


def _strict_sum(values):
    return None if any(v is None for v in values) else float(sum(values))


def _inventory(draft, capss):
    rows = capss.loc[capss.sgg_code.eq(draft['region']) & capss.year.eq(draft['base_year'])].copy()
    # The current planner consumes sector totals. Detail is preserved by the
    # separate adapter, and is never silently summed across incomplete cohorts.
    if rows.empty or rows.sector.duplicated().any():
        raise ValueError('중복 없는 선택 시군구 부문 합계 자료가 필요합니다. 세부 배출원 자료는 별도 확인 후 연결하세요.')
    inventory_long(rows)
    required = {s for records in draft['plans'].values() for r in records for s in POLICY_SECTORS[r['policy_type']]}
    absent = required - set(rows.sector)
    if absent:
        rows = pd.concat([rows, pd.DataFrame([dict(sgg_code=draft['region'], year=draft['base_year'], sector=s) for s in sorted(absent)])], ignore_index=True)
    keep = ['sgg_code', 'year', 'sector', *[k for k in ('source_file', 'source_sha256', 'source_region') if k in rows]]
    for col in SPECIES.values():
        if col not in rows:
            rows[col] = float('nan')
    return json.loads(rows[[*keep, *SPECIES.values()]].sort_values('sector').to_json(orient='records', double_precision=15))


def analyze(draft, inventory, versions):
    validate_config(draft)
    if not isinstance(inventory, list) or not 1 <= len(inventory) <= 25:
        raise ValueError('선택 지역의 배출원 합계는 1~25개 부문이어야 합니다.')
    frame = pd.DataFrame(inventory)
    inventory_long(frame)
    if (set(frame.sgg_code) != {draft['region']} or set(frame.year) != {draft['base_year']}
            or frame.sector.duplicated().any() or not set(SPECIES.values()) <= set(frame)):
        raise ValueError('원장의 배출자료 지역·연도·부문·물질이 맞지 않습니다.')
    check_policy_inventory(draft, frame)
    days = pd.date_range(*evaluation_window(draft))
    packages = {'reference': active_reference(draft), 'A': draft['plans']['A']}
    if draft['b_enabled']:
        packages['B'] = draft['plans']['B']
    policies = {k: [PolicyScenario(**r) for r in records] for k, records in packages.items()}
    for package in policies.values():
        _validate_package(package, [draft['region']], draft['base_year'])
    overlaps = []
    for plan, package in policies.items():
        for i, p in enumerate(package):
            for j in range(i):
                q = package[j]
                if no_industrial_target(vars(p)) or no_industrial_target(vars(q)):
                    continue
                if set(POLICY_SECTORS[p.policy_type]) & set(POLICY_SECTORS[q.policy_type]) and any(is_operating(p, d) and is_operating(q, d) for d in days):
                    overlaps.append(dict(plan=plan, first=j + 1, second=i + 1))
    if overlaps and draft['multi_species']['overlap'] == 'reject':
        raise ValueError('같은 부문·날짜에 여러 조치가 겹칩니다. 대상 중복을 확인하거나 잔여 배출에 순차 적용하는 가정을 명시하세요.')
    pathway = ReferencePathway(draft['activity'], draft['factor'])
    weights = {(r['sector'], y): annual_weights(y, draft['multi_species']['activity'].get(r['sector'], default_activity()))
               for r in inventory for y in days.year.unique()}
    ledger = []
    for day in days:
        factor = pathway.multiplier(draft['base_year'], day.year)
        for row in inventory:
            sector = row['sector']
            weight = float(weights[sector, day.year].loc[day])
            for species, col in SPECIES.items():
                baseline = None if row.get(col) is None else row[col] * factor * weight
                amounts, fractions = {}, {}
                for plan, package in policies.items():
                    remaining, unresolved = 1., False
                    for i, p in enumerate(package):
                        if no_industrial_target(vars(p)):
                            continue
                        if sector not in POLICY_SECTORS[p.policy_type] or not is_operating(p, day) or not p.reduction_pct:
                            continue
                        entry = draft['multi_species']['profiles'][plan][i]['species'][species]
                        if entry['status'] == 'unassessed':
                            if schedule_fraction(p, day) > 0:
                                unresolved = True
                        elif entry['status'] == 'estimated':
                            fraction = p.reduction_pct / 100 * entry['emission_share'] * entry['control_efficiency'] * schedule_fraction(p, day)
                            remaining *= 1 - fraction
                    fractions[plan] = None if unresolved else 1 - remaining
                    amounts[plan] = None if baseline is None or unresolved else baseline * remaining
                for plan in packages:
                    if plan == 'reference':
                        continue
                    ref, alt = amounts['reference'], amounts[plan]
                    # Unknown unchanged stock has a known zero *change*, but no
                    # known reference/alternative total. Never hide missing mass.
                    change = 0. if fractions['reference'] == fractions[plan] == 0 else (None if ref is None or alt is None else alt - ref)
                    ledger.append(dict(plan=plan, region=draft['region'], date=str(day.date()), sector=sector,
                        pollutant=species, inventory_tpy=row.get(col), annual_weight=weight, pathway_multiplier=factor,
                        reference_emission_tonnes=ref, scenario_emission_tonnes=alt,
                        delta_emission_tonnes=change, reduction_tonnes=None if change is None else -change,
                        reference_fraction=fractions['reference'], scenario_fraction=fractions[plan],
                        status='unassessed' if fractions['reference'] is None or fractions[plan] is None else 'missing_inventory' if baseline is None else 'assumed'))
    summary = []
    for plan in packages:
        if plan == 'reference':
            continue
        for species in SPECIES:
            selected = [r for r in ledger if r['plan'] == plan and r['pollutant'] == species]
            summary.append(dict(plan=plan, region=draft['region'], pollutant=species,
                **{k: _strict_sum([r[k] for r in selected]) for k in ('reference_emission_tonnes', 'scenario_emission_tonnes', 'delta_emission_tonnes', 'reduction_tonnes')},
                unresolved_rows=sum(r['status'] == 'unassessed' for r in selected),
                missing_inventory_rows=sum(r['inventory_tpy'] is None for r in selected)))
    conditions = list(CONDITIONS)
    if overlaps:
        conditions.append('겹치는 조치는 등록 순서대로 잔여 배출에 순차 적용한 가정입니다. 대상 집단의 독립성·중복률을 검증한 결과가 아닙니다.')
    return dict(version=VERSION, inventory=deepcopy(inventory), inventory_hash=fingerprint(inventory),
        input_hash=fingerprint(draft), versions=deepcopy(versions), summary=summary, ledger=ledger,
        overlaps=overlaps, conditions=conditions, policy_effect_validated=False)


def _project_rows(draft, analysis):
    records, series = [], []
    days = pd.date_range(*evaluation_window(draft))
    for plan in ('A', 'B') if draft['b_enabled'] else ('A',):
        policies = [PolicyScenario(**r) for r in draft['plans'][plan]]
        local = [r for r in analysis['ledger'] if r['plan'] == plan and r['pollutant'] == draft['pollutant']]
        for day in days:
            selected = [r for r in local if r['date'] == str(day.date())]
            masses = {k: _strict_sum([r[k] for r in selected]) for k in ('reference_emission_tonnes', 'scenario_emission_tonnes', 'delta_emission_tonnes', 'reduction_tonnes')}
            active = any(not no_industrial_target(vars(p)) and is_operating(p, day) and draft['multi_species']['profiles'][plan][i]['species'][draft['pollutant']]['status'] == 'estimated'
                         and p.reduction_pct * schedule_fraction(p, day) * draft['multi_species']['profiles'][plan][i]['species'][draft['pollutant']]['emission_share']
                         * draft['multi_species']['profiles'][plan][i]['species'][draft['pollutant']]['control_efficiency'] > 0 for i, p in enumerate(policies))
            series.append(dict(plan=plan, region=draft['region'], period=str(day.date()), **masses,
                **{k.replace('_tonnes', '_tpy'): None if v is None else v * (366 if day.is_leap_year else 365)
                   for k, v in masses.items() if k != 'reduction_tonnes'},
                neighbor_emission_exposure_tpy=None, weather_fallback_fraction=1., targeted=bool(policies),
                evaluated_days=1, active_days=int(active), scheduled_days=int(any(is_operating(p, day) for p in policies))))
        rows = [r for r in series if r['plan'] == plan]
        total = dict(plan=plan, region=draft['region'])
        for k in ('reference_emission_tonnes', 'scenario_emission_tonnes', 'delta_emission_tonnes', 'reduction_tonnes', 'evaluated_days', 'active_days', 'scheduled_days'):
            total[k] = _strict_sum([r[k] for r in rows]) if k.endswith('tonnes') else sum(r[k] for r in rows)
        for k in ('reference_emission_tpy', 'scenario_emission_tpy', 'delta_emission_tpy'):
            value = _strict_sum([r[k] for r in rows]); total[k] = None if value is None else value / len(rows)
        total.update(neighbor_emission_exposure_tpy=None, weather_fallback_fraction=1., targeted=bool(policies),
            delta_pm25=None, concentration_status='다물질 공동 농도반응 자료 미연결', result_status='assumption_only', policy_effect_validated=False)
        records.append(total)
    return records, series


def compute(draft, inputs):
    from .contracts import ComparisonResult
    check_policy_inventory(draft, inputs.capss)
    analysis = analyze(draft, _inventory(draft, inputs.capss), inputs.versions)
    records, series = _project_rows(draft, analysis)
    return ComparisonResult(records, analysis['conditions'], series, emission_analysis=analysis)


def validate_saved(calculation):
    if 'multi_species' not in calculation['input']:
        if 'emission_analysis' in calculation or 'emission_analysis_hash' in calculation:
            raise ValueError('다물질 결과의 입력 근거가 없습니다.')
        return
    analysis = calculation.get('emission_analysis')
    if not isinstance(analysis, dict) or calculation.get('emission_analysis_hash') != fingerprint(analysis):
        raise ValueError('다물질 원장의 결과 기록이 누락되거나 변경되었습니다.')
    expected = analyze(calculation['input'], analysis['inventory'], calculation['versions'])
    if analysis != expected:
        raise ValueError('다물질 원장의 합계·정책·기간·자료 근거가 일치하지 않습니다.')
    if calculation.get('policy_effect_validated') is not False:
        raise ValueError('다물질 가정 계산을 실측 검증 결과로 표시할 수 없습니다.')
    records, series = _project_rows(calculation['input'], expected)
    if calculation['records'] != records or calculation.get('series') != series:
        raise ValueError('다물질 원장과 화면의 대표 물질 결과가 일치하지 않습니다.')


def joint_model_request(calculation):
    validate_saved(calculation)
    a = calculation['emission_analysis']
    unresolved = sum(r['unresolved_rows'] for r in a['summary'])
    missing = sum(r['missing_inventory_rows'] for r in a['summary'])
    return dict(schema_version='joint_emission_model_request_v1', input_hash=calculation['input_hash'],
        ledger_hash=calculation['emission_analysis_hash'], versions=deepcopy(calculation['versions']),
        region=calculation['input']['region'], period=list(evaluation_window(calculation['input'])),
        timezone='Asia/Seoul', resolution='daily_sector_mass', unit='tonnes_per_KST_calendar_day',
        species=list(SPECIES), policy_effect_validated=False, runnable=False,
        blockers=[*(['정책별 물질 효과 미평가'] if unresolved else []), *(['배출 재고 누락'] if missing else []),
            '모형 화학종 배분·격자·시간 배분 미연결', '공통 기상·초기·경계조건 및 영역 외 배출 미연결',
            '독립 관측·복합 감축 시뮬레이션 검증 미연결'],
        inventory=deepcopy(a['inventory']), policy_profiles=deepcopy(calculation['input']['multi_species']),
        policies=deepcopy(calculation['input']['plans']), ledger=deepcopy(a['ledger']),
        concentration_response=None, conditions=deepcopy(a['conditions']))
