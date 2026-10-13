"""Explicit reference assumptions for screening; never fitted policy effects.

All coefficients travel with the saved request. Replaying a plan reads no files.
The regional concentration response, standard population and costs are declared
scenario assumptions, distinct from the published health and valuation inputs.
"""
from copy import deepcopy
import json
from pathlib import Path

NOTICE = ('예비평가 · 지역 인구 또는 직접 입력 인구를 반영합니다. 농도 반응·정책 효율·비용 단가는 '
          '참고 가정이며 실제 정책효과나 사업 견적은 추가 확인이 필요합니다.')
FIELDS = {'reference_pm25': (0., 500.), 'full_reduction_pm25': (0., 100.),
          'emission_scale_tpy': (1., 1e8),
          'population': (0., 1e8), 'beta': (0., 1.), 'baseline_rate': (0., 100000.),
          'vsl': (0., 1e9)}


def default_profile():
    """Source-backed health values plus named, editable illustrative assumptions."""
    root = Path(__file__).resolve().parents[2] / 'data/korea_impact'
    catalog = json.loads((root / 'catalog.json').read_text(encoding='utf-8'))
    derived = json.loads((root / 'derived.json').read_text(encoding='utf-8'))
    stroke = next(r for r in derived['coefficients'] if r['endpoint'] == 'stroke')
    return dict(version=1, reference_pm25=20., full_reduction_pm25=1., emission_scale_tpy=1000., population=100000.,
                beta=stroke['beta_central_per_ug_m3'], baseline_rate=catalog['baseline']['per_100000_year'],
                vsl=derived['valuation']['million_krw_per_statistical_death']['central'],
                price_year=derived['valuation']['price_year'],
                health_source='Oh et al. 2025, Table 3 Model 4; 65+ stroke I60-I69; https://doi.org/10.4178/epih.e2025028',
                baseline_source='통계청 2025 고령자 통계: 2024 전국 65+ 뇌혈관질환 사망률, 211.5/10만명/년; 지역에 이전하는 가정',
                value_source='Shin 2017 Table 6, 2015년 VSL 700백만원 × 2024 CPI 114.18 / 2015 CPI 94.861; https://doi.org/10.5620/eht.e2017020',
                assumption_source='앱 참고 가정 v1: 기준 20 µg/m³, 선택 지역·물질 배출률 1000t/년 감소 시 1 µg/m³ 선형 반응, 65+ 표준인구 10만명. 실증 추정값 아님.')


def validate_profile(value):
    from .impact_contract import number, text
    keys = set(FIELDS) | {'version', 'price_year', 'health_source', 'baseline_source', 'value_source', 'assumption_source'}
    if isinstance(value, dict) and 'reference_pm25_context' in value:
        keys.add('reference_pm25_context')
        c = value['reference_pm25_context']
        required = {'mode','region','year','mean','valid_days','expected_days','source_hash','source','source_url','interpretation'}
        if (not isinstance(c, dict) or set(c) != required or c['mode'] not in ('observed','manual')
                or type(c['year']) is not int or not 2000 <= c['year'] <= 2100
                or type(c['valid_days']) is not int or type(c['expected_days']) is not int
                or c['expected_days'] not in (365,366) or not 0 <= c['valid_days'] <= c['expected_days']
                or c['valid_days']/c['expected_days'] < .75):
            raise ValueError('기준농도 관측 출처·관측률을 확인해 주세요.')
        for field in ('region','source_hash','source','source_url','interpretation'):
            text(c[field], field)
        number(c['mean'], 'observed reference mean', 0, 500)
        if c['mode'] == 'observed' and value['reference_pm25'] != c['mean']:
            raise ValueError('기준농도와 관측 출처가 다릅니다. 직접 입력 여부를 확인해 주세요.')
    if isinstance(value, dict) and 'population_context' in value:
        keys.add('population_context')
        context = value['population_context']
        expected = {'mode', 'region', 'reference_date', 'total', 'age65', 'area_km2', 'density_per_km2', 'source', 'source_url', 'source_hash'}
        if not isinstance(context, dict) or set(context) != expected or context['mode'] not in ('regional', 'manual'):
            raise ValueError('지역 인구 출처 형식을 확인해 주세요.')
        from datetime import date
        date.fromisoformat(context['reference_date'])
        for key in ('region', 'source', 'source_url', 'source_hash'):
            text(context[key], key)
        for key in ('total', 'age65', 'area_km2', 'density_per_km2'):
            number(context[key], key, 0, 1e9)
        if context['age65'] > context['total'] or context['area_km2'] <= 0:
            raise ValueError('지역 인구·면적을 확인해 주세요.')
        if context['mode'] == 'regional' and value['population'] != context['age65']:
            raise ValueError('지역 인구와 적용 인구가 다릅니다. 직접 입력 여부를 확인해 주세요.')
    if not isinstance(value, dict) or set(value) != keys or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('대표 가정의 버전을 확인해 주세요.')
    for field, (low, high) in FIELDS.items():
        number(value[field], field, low, high)
    if value['full_reduction_pm25'] > value['reference_pm25']:
        raise ValueError('전량 감축 시 농도 변화는 기준농도 이하로 설정해 주세요.')
    if type(value['price_year']) is not int or not 2000 <= value['price_year'] <= 2100:
        raise ValueError('대표 가정의 가격연도를 확인해 주세요.')
    for field in ('health_source', 'baseline_source', 'value_source', 'assumption_source'):
        text(value[field], field)


def resolve_assessment(calculation):
    """Generate a conditional response for the selected receptor only."""
    from .impact import model_request
    from .impact_contract import empty_assessment
    original = calculation['input']['assessment']
    if 'representative' not in original:
        return deepcopy(original)
    p = original['representative']
    validate_profile(p)
    request = model_request(calculation)
    if request['period_kind'] == 'representative_months':
        raise ValueError('대표 가정은 장기·단기 배출 계획에서 사용하세요.')
    region = calculation['input']['region']
    annual = calculation['input']['project_kind'] == 'long_term'
    ledger = calculation.get('series', []) if annual else calculation['records']
    rows = [r for r in ledger if r['region'] == region]
    config = empty_assessment()
    if not rows or any(r['delta_emission_tpy'] is None for r in rows):
        return config
    concentration = [dict(plan=r['plan'], period=r['period'] if annual else request['periods'][0], region=region,
        reference_pm25=p['reference_pm25'],
        delta_pm25=r['delta_emission_tpy'] / p['emission_scale_tpy'] * p['full_reduction_pm25']) for r in rows]
    if any(r['reference_pm25'] + r['delta_pm25'] < 0 for r in concentration):
        return config
    reference = p.get('reference_pm25_context', {})
    if reference.get('mode') == 'observed' and reference['region'] != region:
        raise ValueError('기준농도 관측과 선택 지역이 다릅니다. 관측 기준을 다시 적용해 주세요.')
    reference_note = (f'기준농도: {reference["year"]}년 지역 실측 {reference["mean"]:g} µg/m³, '
                      f'{reference["valid_days"]}/{reference["expected_days"]}일, SHA256 {reference["source_hash"]}. '
                      '과거 참고농도이며 정책 미시행 반사실이나 평가연도 예측이 아닙니다. '
                      if reference.get('mode') == 'observed' else '')
    applied = reference_note + f'적용값: 기준 {p["reference_pm25"]:g} µg/m³, {p["emission_scale_tpy"]:g}t/년 감축 시 {p["full_reduction_pm25"]:g} µg/m³. '
    config['response'] = dict(request_hash=request['request_hash'], source=applied + '초기값 근거: ' + p['assumption_source'],
        model_id='illustrative_local_linear_v1', meteorology='고정 참고 조건; 기상 예측 미사용',
        boundary='선택 시군구 내부 동일 반응; 다른 지역 배출 변화의 이동 미반영',
        validation_note=NOTICE, concentration_unit='ug_m3', period_kind=request['period_kind'],
        scope_note='선택 지역·선택 물질의 평균 배출률 변화 ÷ 참고 배출규모 × 농도 반응 가정. 절대 총배출 결측은 그대로 보존하며 확인 가능한 변화량만 사용. 다른 지역 이동은 제외.',
        cases={'central': concentration})
    periods = request['periods']
    context = p.get('population_context', {})
    if context.get('mode') == 'regional' and context['region'] != region:
        raise ValueError('인구 자료와 선택 지역이 다릅니다. 지역 인구를 다시 적용해 주세요.')
    population_source = (f'{context["source"]}; {context["reference_date"]}; {context["source_url"]}; SHA256 {context["source_hash"]}'
                         if context.get('mode') == 'regional' else f'65세 이상 평가 인구 직접 입력·가정: {p["population"]:g}명')
    config['population'] = dict(source=population_source,
        spatial_assumption='선택 지역 내부 동일 노출; 평가기간 내 인구 고정',
        rows=[dict(period=t, region=region, group='65+', age_min=65, age_max=130, population=p['population']) for t in periods])
    config['health'] = dict(source=f'적용 β={p["beta"]:g}; 초기값 근거: ' + p['health_source'], endpoint='stroke', endpoint_type='mortality', age_min=65, age_max=130,
        beta_per_ug_m3={'central': p['beta']}, baseline_source=f'적용률={p["baseline_rate"]:g}/10만명/년; 초기값 근거: ' + p['baseline_source'],
        baseline_rates=[dict(period=t, region=region, group='65+', per_100000_year=p['baseline_rate']) for t in periods],
        lag_assumption='steady_state_annual_no_lag')
    config['valuation'] = dict(source=f'적용값={p["vsl"]:g}백만원, {p["price_year"]}년 가격; 초기값 근거: ' + p['value_source'], method='VSL', million_krw_per_case={'central': p['vsl']},
        price_year=p['price_year'], cost_price_year=p['price_year'],
        cost_scope_note='선택 지역의 비용 가정과 65세 이상 뇌졸중 사망 편익만 비교; 기타 질환·사회적 후생 제외',
        savings_exclude_health=True)
    return config


def default_cost_profile():
    return dict(version=1, investment_per_tpy=10., operating_per_tonne=1.,
                savings_per_tonne=0., disruption_per_tonne=0., price_year=2024,
                source='앱 참고 단가 가정 v1 (2024 고정가격): 연간 감축능력 1t당 초기 투자 10백만원, 감축 1t당 운영 1백만원. 절감·중단손실 0은 제외 가정. 견적·학습값 아님.')


def validate_cost_profile(p):
    from .impact_contract import number, text
    keys = set(default_cost_profile())
    if not isinstance(p, dict) or set(p) != keys or type(p['version']) is not int or p['version'] != 1:
        raise ValueError('대표 비용 단가의 버전을 확인해 주세요.')
    for name in ('investment_per_tpy', 'operating_per_tonne', 'savings_per_tonne', 'disruption_per_tonne'):
        number(p[name], name, 0, 1e8)
    if type(p['price_year']) is not int or not 2000 <= p['price_year'] <= 2100:
        raise ValueError('비용의 가격연도를 확인해 주세요.')
    text(p['source'], '비용 단가 출처')


def resolve_costs(draft, calculation):
    """Keep complete manual totals; infer only when representative mode is selected.

    Long-term recurring amounts use average annual reduction; initial capacity
    uses peak annual reduction. Short-term has no capacity investment by default.
    """
    from .economics import FIELDS
    config = deepcopy(draft['decision_support']['economics'])
    p = config.get('representative')
    if p is None:
        return config
    for plan in ('A', 'B'):
        if all(config['plans'][plan][field] is not None for field in FIELDS):
            continue
        if calculation is None:
            continue
        annual = draft['project_kind'] == 'long_term'
        records = calculation.get('series', []) if annual else calculation['records']
        rows = [r for r in records if r['plan'] == plan and r['region'] == draft['region']]
        quantities = [r.get('reduction_tonnes') for r in rows]
        if not quantities or any(v is None or v < -1e-9 for v in quantities):
            continue
        quantities = [max(v, 0.) for v in quantities]
        capacity = max(quantities) if annual else 0.
        amount = sum(quantities) / len(quantities) if annual else sum(quantities)
        estimates = dict(investment=capacity * p['investment_per_tpy'], operating=amount * p['operating_per_tonne'],
                         savings=amount * p['savings_per_tonne'], disruption=amount * p['disruption_per_tonne'])
        for field in FIELDS:
            if config['plans'][plan][field] is None:
                config['plans'][plan][field] = estimates[field]
    return config
