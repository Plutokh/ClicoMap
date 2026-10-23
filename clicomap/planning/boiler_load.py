"""Bounded inspection-copy response; energy equivalence remains an explicit scenario."""
from copy import deepcopy
import math

VERSION = 'boiler-load-v1'
RESPONSE = ('fuel_nm3_h', 'nox_ppm_4pct_o2', 'co_ppm_4pct_o2')


def number(value, label, *, positive=False, maximum=None):
    if (type(value) not in (int, float) or not math.isfinite(value) or
            (value <= 0 if positive else value < 0) or
            (maximum is not None and value > maximum)):
        raise ValueError(label + '의 유한한 값과 단위를 확인하세요.')
    return value


def operating_point(profile, load):
    """Interpolate adjacent actual loads, never nominal band centres or extrapolate."""
    number(load, '부하율', positive=True)
    points = sorted(deepcopy(profile['points']), key=lambda r: r['load_percent'])
    if len(points) < 2 or len({r['load_percent'] for r in points}) != len(points):
        raise ValueError('부하 측정점이 부족하거나 중복되었습니다.')
    for p in points:
        number(p['load_percent'], '원문 부하율', positive=True)
        for key in RESPONSE:
            number(p[key], '원문 ' + key, positive=key == 'fuel_nm3_h')
    lo, hi = points[0]['load_percent'], points[-1]['load_percent']
    if not lo <= load <= hi:
        raise ValueError(f'확보한 실제 부하 {lo}~{hi}% 범위만 계산합니다. 외삽하지 않습니다.')
    for p in points:
        if p['load_percent'] == load:
            return dict(load_percent=load, **{k:p[k] for k in RESPONSE},
                status='검사사본 측정점', lower_load=load, upper_load=load, interpolation_weight=0.)
    a, b = next((a, b) for a, b in zip(points, points[1:]) if a['load_percent'] < load < b['load_percent'])
    w = (load - a['load_percent']) / (b['load_percent'] - a['load_percent'])
    return dict(load_percent=load, **{k:a[k] + w * (b[k] - a[k]) for k in RESPONSE},
        status='측정점 사이 구간 보간 대용값', lower_load=a['load_percent'], upper_load=b['load_percent'],
        interpolation_weight=w)


def assess(data, request):
    keys = {'question', 'profile_use', 'site_note', 'reference_load', 'alternative_load', 'reference_hours',
        'period_hours', 'basis', 'reference_efficiency', 'alternative_efficiency', 'efficiency_note',
        'lhv_mj_nm3', 'lhv_note', 'gas_price_krw_nm3', 'price_note', 'confirmed'}
    if not isinstance(request, dict) or set(request) != keys:
        raise ValueError('보일러 비교 입력 항목을 확인하세요.')
    r = deepcopy(request)
    if r['confirmed'] is not True:
        raise ValueError('자료 적용범위·보간·운전조건·가정을 확인하세요.')
    for key in ('question', 'site_note', 'efficiency_note', 'lhv_note', 'price_note'):
        if not isinstance(r[key], str) or len(r[key]) > 4000:
            raise ValueError('설명은 4,000자 이내의 문장으로 입력하세요.')
    if r['profile_use'] not in ('historical_test', 'other_site_proxy') or not r['site_note'].strip():
        raise ValueError('검사사례 재현 또는 다른 현장 대용 여부와 적용 설명을 확인하세요.')
    if r['basis'] not in ('equal_hours', 'equal_useful_heat'):
        raise ValueError('같은 운전시간 또는 같은 열공급량 비교를 선택하세요.')
    number(r['reference_hours'], '기준 운전시간', positive=True)
    number(r['period_hours'], '분석기간 시간', positive=True)
    if r['reference_hours'] > r['period_hours']:
        raise ValueError('운전시간은 분석기간 시간을 넘을 수 없습니다.')
    profile = data['records']['profile']
    ref = operating_point(profile, r['reference_load'])
    alt = operating_point(profile, r['alternative_load'])
    ref['hours'] = r['reference_hours']
    ref['fuel_nm3'] = number(ref['fuel_nm3_h'] * ref['hours'], '기준 연료 사용량')
    ref['useful_heat_kwh'] = alt['useful_heat_kwh'] = None
    if r['basis'] == 'equal_hours':
        if any(r[k] is not None for k in ('reference_efficiency', 'alternative_efficiency', 'lhv_mj_nm3')):
            raise ValueError('같은 시간 비교에는 열효율·발열량을 적용하지 않습니다.')
        alt['hours'] = ref['hours']
        alt['fuel_nm3'] = number(alt['fuel_nm3_h'] * alt['hours'], '대안 연료 사용량')
    else:
        for key in ('reference_efficiency', 'alternative_efficiency'):
            number(r[key], '저위발열량 기준 유효 열효율', positive=True, maximum=1)
        number(r['lhv_mj_nm3'], 'LNG 저위발열량', positive=True)
        if not r['efficiency_note'].strip() or not r['lhv_note'].strip():
            raise ValueError('효율의 근거와 연료 체적·저위발열량 기준을 입력하세요.')
        # Same fuel and volume reference state is required; LHV cancels for fuel and hours.
        alt['fuel_nm3'] = number(ref['fuel_nm3'] * r['reference_efficiency'] / r['alternative_efficiency'], '대안 연료 사용량')
        alt['hours'] = number(alt['fuel_nm3'] / alt['fuel_nm3_h'], '대안 필요 운전시간')
        if alt['hours'] > r['period_hours']:
            raise ValueError('같은 열공급량을 채울 대안 운전시간이 분석기간을 넘습니다. 부하·기간을 조정하세요.')
        heat = number(ref['fuel_nm3'] * r['lhv_mj_nm3'] * r['reference_efficiency'] / 3.6, '가정 유효열량')
        ref['useful_heat_kwh'] = alt['useful_heat_kwh'] = heat
    price = r['gas_price_krw_nm3']
    if price is not None:
        number(price, '동일 LNG 단가')
        if not r['price_note'].strip():
            raise ValueError('연료단가의 가격시점·세금·적용 가정을 입력하세요.')
    for p in (ref, alt):
        p['gas_cost_krw'] = None if price is None else number(p['fuel_nm3'] * price, '가정 연료비')
        p['operation_status'] = '검사점의 정상상태 응답을 입력 운전시간 동안 유지하는 사용자 시나리오'
    savings = dict(fuel_nm3=ref['fuel_nm3'] - alt['fuel_nm3'],
        gas_cost_krw=None if price is None else ref['gas_cost_krw'] - alt['gas_cost_krw'],
        nox_concentration_ppm_4pct_o2=ref['nox_ppm_4pct_o2'] - alt['nox_ppm_4pct_o2'],
        nox_reduction_kg=None, pm25_reduction_kg=None, health_benefit_krw=None,
        actual_installation_paid_krw=None, actual_incremental_om_krw=None, full_net_benefit_krw=None)
    return dict(schema_version=1, model_version=VERSION, title='산업용 보일러 부하·열공급 조건 비교',
        request=r, reference=ref, alternative=alt, savings=savings,
        profile_snapshot=deepcopy(profile), source_snapshot=deepcopy(data['manifest']),
        data_versions=deepcopy(data['versions']), limitations=deepcopy(data['records']['limitations']),
        method='실제 부하를 독립변수로 한 인접 2점의 구간 선형 보간. 범위 외 계산 금지.',
        validated_nonlinear_combustion_model=False, causal_policy_effect_verified=False,
        missing_inputs=deepcopy(data['records']['missing_inputs']))
