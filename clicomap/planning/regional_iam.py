"""Annual receptor-specific health integration with explicit evidence boundaries.

No emission-tonne to concentration conversion is invented here. A paired CTM
exposure is required. The public adapter replays one indivisible joint scenario.
"""
from copy import deepcopy
import math

from .documents import fingerprint
from .impact_contract import number, text, fields


def annual_health(request):
    """Cross concentration cases with epidemiology, without assuming independence.

    Delta = policy minus reference. Baseline mortality is at reference exposure.
    Annual outcomes are steady-state expected events, not life-years or patients.
    """
    fields(request, 'schema title period_kind age_min age_max endpoint icd10 risk population exposures valuation price_year discount_rate sources assumptions', '지역 건강평가')
    if type(request['schema']) is not int or request['schema'] != 1 or request['period_kind'] != 'annual_mean':
        raise ValueError('건강평가는 온전한 연평균 노출이 필요합니다. 대표 4개월·단기 농도를 연간으로 환산하지 않습니다.')
    for key in ('title', 'endpoint', 'icd10'):
        text(request[key], key)
    if any(type(request[k]) is not int or not 0 <= request[k] <= 130 for k in ('age_min', 'age_max')) or request['age_min'] > request['age_max']:
        raise ValueError('역학연구의 연령 범위를 확인하세요.')
    if not isinstance(request['sources'], list) or not request['sources'] or not isinstance(request['assumptions'], list):
        raise ValueError('출처와 이전 가정을 기록하세요.')
    for value in request['sources'] + request['assumptions']:
        text(value, '출처·가정')
    fields(request['risk'], 'low central high increment_ug_m3', '역학위험')
    risk = request['risk']
    increment = number(risk['increment_ug_m3'], '위험비 노출 증가폭', .01, 100)
    hrs = [number(risk[k], '위험비', .01, 10) for k in ('low', 'central', 'high')]
    if hrs != sorted(hrs):
        raise ValueError('위험비는 낮음 ≤ 중심 ≤ 높음이어야 합니다.')
    if type(request['price_year']) is not int or not 1900 <= request['price_year'] <= 2100:
        raise ValueError('가격·할인의 기준연도를 확인하세요.')
    discount = number(request['discount_rate'], '할인율', 0, 1)
    valuation = request['valuation']
    if valuation is not None:
        fields(valuation, 'low central high price_year unit', '통계적 사망위험 가치')
        if valuation['unit'] != 'million_KRW_per_statistical_death' or valuation['price_year'] != request['price_year']:
            raise ValueError('VSL의 단위와 가격 기준연도를 맞춰 주세요.')
        vals = [number(valuation[k], 'VSL', 0, 1e6) for k in ('low', 'central', 'high')]
        if vals != sorted(vals):
            raise ValueError('VSL 범위의 순서를 확인하세요.')
    population = {}
    if not isinstance(request['population'], list) or not 1 <= len(request['population']) <= 5000:
        raise ValueError('지역·연도별 인구와 기저 사망률이 필요합니다.')
    for row in request['population']:
        fields(row, 'region year population baseline_per_100000_year age_min age_max', '인구·기저사망률 행')
        text(row['region'], '지역')
        if type(row['year']) is not int or not 1900 <= row['year'] <= 2100:
            raise ValueError('평가연도 형식을 확인하세요.')
        if any(type(row[k]) is not int or row[k] != request[k] for k in ('age_min','age_max')):
            raise ValueError('인구·기저사망률의 연령을 역학연구와 일치시켜 주세요.')
        number(row['population'], '인구', 0, 1e9)
        number(row['baseline_per_100000_year'], '기저 사망률', 0, 100000)
        key = (row['region'], row['year'])
        if key in population:
            raise ValueError('지역·연도 중복으로 인구가 이중 계상됩니다.')
        population[key] = row
    exposures = request['exposures']
    if not isinstance(exposures, dict) or 'central' not in exposures or not 1 <= len(exposures) <= 12:
        raise ValueError('central을 포함한 농도 시나리오를 확인하세요.')
    detail = []
    for case, rows in exposures.items():
        text(case, '농도 시나리오')
        if not isinstance(rows, list) or len(rows) != len(population):
            raise ValueError('농도와 인구의 모든 지역·연도를 일치시켜 주세요.')
        seen = set()
        for row in rows:
            fields(row, 'region year delta_pm25_ug_m3', '농도 변화 행')
            text(row['region'], '농도 지역')
            if type(row['year']) is not int:
                raise ValueError('농도 연도는 정수여야 합니다.')
            key = (row['region'], row['year'])
            if key not in population or key in seen:
                raise ValueError('농도 지역·연도가 누락 또는 중복되었습니다.')
            seen.add(key)
            delta = number(row['delta_pm25_ug_m3'], '정책−기준 농도', -100, 100)
            if any(abs(math.log(risk[axis]) / increment * delta)>50 for axis in ('low','central','high')):
                raise ValueError('농도·위험비 조합이 건강 계산의 수치 범위를 초과합니다.')
            pop = population[key]
            baseline = pop['population'] * pop['baseline_per_100000_year'] / 100000
            events = {axis: baseline * -math.expm1(math.log(risk[axis]) / increment * delta)
                      for axis in ('low','central','high')}
            factor = (1 + discount) ** (row['year'] - request['price_year'])
            record = dict(case=case, **row, population=pop['population'], reference_expected_deaths=baseline,
                          avoided_deaths=events, minimum_avoided_deaths=min(events.values()),
                          maximum_avoided_deaths=max(events.values()))
            if valuation is not None:
                corners = [e * valuation[axis] / factor for e in events.values() for axis in ('low','central','high')]
                record['benefit_pv_million_krw'] = dict(central=events['central'] * valuation['central'] / factor,
                                                       low=min(corners), high=max(corners))
            detail.append(record)
    # Each risk parameter is shared across receptors; never sum each row's best
    # unrelated corner. Separate concentration cases are whole joint scenarios.
    cases = []
    for case in exposures:
        part = [r for r in detail if r['case'] == case]
        totals = {axis: math.fsum(r['avoided_deaths'][axis] for r in part) for axis in ('low','central','high')}
        result = dict(case=case, avoided_deaths=totals, low=min(totals.values()), high=max(totals.values()))
        if valuation is not None:
            discounted = {axis: math.fsum(r['avoided_deaths'][axis] / (1 + discount) ** (r['year']-request['price_year']) for r in part)
                          for axis in ('low','central','high')}
            corners = [d * valuation[axis] for d in discounted.values() for axis in ('low','central','high')]
            result['benefit_pv_million_krw'] = dict(central=discounted['central'] * valuation['central'], low=min(corners), high=max(corners))
        cases.append(result)
    return dict(schema=1, request=deepcopy(request), request_hash=fingerprint(request), rows=detail, cases=cases,
                uncertainty='scenario_sensitivity_not_joint_95_percent_CI',
                policy_causal_validation=False, health_outcome_validation=False,
                method='population * baseline_rate / 100000 * (1 - exp(log(HR) / increment * (C_policy - C_reference)))',
                limits=['연도별 정상상태 건강위험 이전 계산이며 생존 코호트·사망시점 지연·경쟁위험을 추적하지 않습니다.',
                        '물질별 사망위험과 단기·장기 사망영향은 중복될 수 있으므로 자동 합산하지 않습니다.',
                        '시나리오와 계수 범위는 전체 모형 불확실성을 포함한 신뢰구간이 아닙니다.'])


def performance_check(metrics):
    """Evaluate reported criteria without treating publication claims as our test."""
    for key in ('nmb_pct','nme_pct','r'):
        number(metrics[key], key, -10000, 10000)
    nmb, nme, r = abs(metrics['nmb_pct']), metrics['nme_pct'], metrics['r']
    if not 0 <= nme or not -1 <= r <= 1:
        raise ValueError('농도 검증 지표의 범위를 확인하세요.')
    return dict(criteria_passed=nmb < 30 and nme < 50 and r > .40,
                goal_passed=nmb < 10 and nme < 35 and r > .70,
                origin='published_metrics_only', independently_reproduced=False)


def published_assessment(evidence):
    """Exact published joint-policy replay; deliberately accepts no budget/rate."""
    if evidence.get('schema') != 1 or evidence['chemistry']['application'] != 'published_joint_policy_only_no_scaling_no_single_precursor_decomposition':
        raise ValueError('공개 연간 사례의 적용범위가 일치하지 않습니다.')
    h, v = evidence['health'], evidence['valuation']
    request = dict(schema=1, title=evidence['title'], period_kind=evidence['chemistry']['period_kind'],
        age_min=h['age_min'], age_max=h['age_max'], endpoint=h['endpoint'], icd10=h['icd10'],
        risk=dict(**h['rr_per_10_ug_m3'], increment_ug_m3=10),
        population=[dict(region=r['id'], year=h['demographic_year'], population=r['population_65_plus'],
            baseline_per_100000_year=h['baseline_per_100000_year'], age_min=h['age_min'], age_max=h['age_max']) for r in evidence['regions']],
        exposures={'central':[dict(region=r['id'], year=h['demographic_year'], delta_pm25_ug_m3=r['delta_pm25_pwc_ug_m3']) for r in evidence['regions']]},
        valuation=dict(low=v['lower'], central=v['central'], high=v['upper'], price_year=v['price_year'], unit=v['unit']),
        price_year=v['price_year'], discount_rate=0,
        sources=[s['url'] for s in evidence['sources']+evidence['reused_sources']], assumptions=evidence['limitations'])
    result = annual_health(request)
    result['evidence'] = deepcopy(evidence)
    result['validation'] = [dict(**r, **performance_check(r)) for r in evidence['published_performance']]
    result['status'] = 'published_chemistry_replay_with_conditional_health_transfer'
    result['seal'] = fingerprint(result)
    return result


def health_sensitivity(reference, selected, override):
    """Hold the published case fixed and rerun one hypothetical health input."""
    fields(override, 'key value quote', '대기·건강 민감도')
    text(override['quote'],'변경 조건 원문')
    key = override['key']
    request = deepcopy(reference['request'])
    before = [row for row in reference['rows'] if selected in ('ALL',row['region'])]
    if not before:
        raise ValueError('대상 권역을 먼저 선택해 주세요.')
    if key == 'exposure':
        if selected == 'ALL':
            raise ValueError('농도 변화에 적용할 한 권역을 알려주세요. 공개 사례의 다른 권역은 유지합니다.')
        value = number(override['value'],'연평균 PM2.5 변화',-100,100)
        row = next(row for row in request['exposures']['central'] if row['region']==selected)
        original = row['delta_pm25_ug_m3']
        row['delta_pm25_ug_m3'] = value
    elif key == 'risk':
        value = number(override['value'],'위험비',.01,10)
        original = request['risk']['central']
        # The stress value is one user assumption. A study interval around it
        # cannot be constructed from the original study's limits.
        request['risk'].update(low=value,central=value,high=value)
    elif key == 'valuation':
        value = number(override['value'],'2024년 가격 사망위험 가치',0,1e6)
        original = request['valuation']['central']
        request['valuation'].update(low=value,central=value,high=value)
    else:
        raise ValueError('비교할 건강 입력 하나를 알려주세요.')
    if key in ('risk','valuation') and selected!='ALL':
        # A change requested for one receptor must not leak to the other four.
        request['population']=[row for row in request['population'] if row['region']==selected]
        request['exposures']['central']=[row for row in request['exposures']['central'] if row['region']==selected]
    request['assumptions'].append('사용자가 지정한 한 변수의 중심값 민감도. 범위는 이 분석에서 재추정하지 않음.')
    after=annual_health(request)

    def totals(rows):
        return dict(deaths=math.fsum(r['avoided_deaths']['central'] for r in rows),
                    benefit=math.fsum(r['benefit_pv_million_krw']['central'] for r in rows)/100)

    initial=totals(before)
    changed=totals([row for row in after['rows'] if selected in ('ALL',row['region'])])
    return dict(input=deepcopy(override),original=original,reference=initial,scenario=changed,
                difference={metric:changed[metric]-initial[metric] for metric in initial},assessment=after)
