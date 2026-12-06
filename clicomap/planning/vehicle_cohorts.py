"""Source-linked, speed-dependent hot tailpipe accounting for explicit cohorts."""
from copy import deepcopy
from datetime import date
import math
import re

VERSION = 'vehicle_cohorts_v1'
POLLUTANTS = ('NOx', 'PM2.5')
EXCLUDED = ['냉간 시동 배출', '타이어·브레이크 마모·도로 재비산', '역외 발전·차량 제조 배출',
            '대기 중 2차 생성·이동·농도 변화', '건강편익·사회적 순편익']


def _number(value, label, low=None, high=None):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(label + ': 유한한 숫자가 필요합니다.')
    if low is not None and value < low or high is not None and value > high:
        raise ValueError(label + ': 적용 범위를 벗어났습니다.')
    return value


def _month(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', value):
        raise ValueError('제작연월은 YYYY-MM이어야 합니다.')
    date.fromisoformat(value + '-01')
    return value


def emission_factor(formula, speed_kmh):
    """Evaluate a closed formula vocabulary; never execute expression strings."""
    _number(speed_kmh, '속도', 5, 120)
    kinds = dict(power={'kind', 'a', 'b'}, quadratic={'kind', 'c0', 'c1', 'c2'},
                 exponential={'kind', 'a', 'b'}, constant={'kind', 'value'})
    if not isinstance(formula, dict) or formula.get('kind') not in kinds or set(formula) != kinds[formula['kind']]:
        raise ValueError('지원되는 배출계수 식과 계수만 입력하세요.')
    for key, value in formula.items():
        if key != 'kind':
            _number(value, '배출계수 ' + key)
    try:
        if formula['kind'] == 'power': value = formula['a'] * speed_kmh ** formula['b']
        elif formula['kind'] == 'quadratic': value = formula['c0'] + formula['c1']*speed_kmh + formula['c2']*speed_kmh**2
        elif formula['kind'] == 'exponential': value = formula['a'] * math.exp(formula['b']*speed_kmh)
        else: value = formula['value']
    except OverflowError:
        raise ValueError('배출계수 식이 수치 범위를 벗어났습니다.') from None
    return _number(value, '계산된 g/km', 0)


def deterioration(vehicle_type, fuel, model_month, inventory_year, pollutant):
    """CAPSS VII PDF176-177; annual age approximation disclosed in results."""
    model_year = int(_month(model_month)[:4])
    age = inventory_year - model_year
    if age < 0: raise ValueError('제작연월이 평가연도 이후입니다.')
    if model_year <= 2000: return 1.
    if fuel == 'diesel':
        warranty = 3 if vehicle_type == 'bus_large' else 5
        rate, cap = (.02, 1.2) if pollutant == 'NOx' else (.05, 1.5)
    elif vehicle_type.startswith('passenger_small') and fuel in ('gasoline', 'lpg'):
        warranty, rate, cap = 10, .1, 2.
    else:
        return 1.  # CNG deterioration is not inferred from gasoline or diesel.
    return min(cap, 1 + max(0, age-warranty)*rate)


def _validate_factors(factors):
    if not isinstance(factors, list) or not factors:
        raise ValueError('검토된 배출계수 표가 필요합니다.')
    ids = set()
    for row in factors:
        if not isinstance(row, dict) or not row.get('id') or row['id'] in ids:
            raise ValueError('배출계수 식별자가 비어 있거나 중복됐습니다.')
        ids.add(row['id'])
        if row.get('pollutant') not in POLLUTANTS or not row.get('vehicle_type') or not row.get('fuel'):
            raise ValueError('배출계수의 차종·연료·물질을 확인하세요.')
        if _month(row['model_start']) > _month(row['model_end']):
            raise ValueError('배출계수 제작연월 범위를 확인하세요.')
        lo = _number(row['speed_min_kmh'], '계수 최소 속도', 5, 120)
        hi = _number(row['speed_max_kmh'], '계수 최대 속도', 5, 120)
        if lo > hi or any(type(row[k]) is not bool for k in ('speed_min_inclusive', 'speed_max_inclusive')):
            raise ValueError('배출계수 속도 구간을 확인하세요.')
        lower, upper = row['temperature_min_c'], row['temperature_max_c']
        for temperature in (lower, upper):
            if temperature is not None: _number(temperature, '계수 기온')
        if lower is not None and upper is not None and lower >= upper:
            raise ValueError('배출계수 기온 구간을 확인하세요.')
        if (type(row['pm_scale']) not in (int, float) or row['pm_scale'] not in (1, .92)
                or row['pollutant'] == 'NOx' and row['pm_scale'] != 1):
            raise ValueError('PM2.5 분율을 NOx에 적용할 수 없습니다.')
        if (not isinstance(row['source_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', row['source_sha256'])
                or not isinstance(row['source_url'], str) or not row['source_url'].startswith('https://')
                or type(row['source_page']) is not int or row['source_page'] <= 0):
            raise ValueError('배출계수 원문의 출처·해시·페이지가 필요합니다.')


def weighted_factor(cohort, factors, pollutant, bins):
    """Look up reviewed speed-dependent factors and weight them by vehicle-km."""
    if not isinstance(bins, list) or not 1 <= len(bins) <= 100:
        raise ValueError('속도별 VKT 비중을 1~100개 입력하세요.')
    if not math.isclose(math.fsum(_number(b['vkt_share'], 'VKT 비중', 0, 1) for b in bins), 1., abs_tol=1e-9):
        raise ValueError('속도 구간의 VKT 비중 합계는 1이어야 합니다.')
    value, used = 0., []
    temperature = cohort['ambient_temperature_c']
    if temperature is not None: _number(temperature, '외기온도', -80, 70)
    for part in bins:
        speed = _number(part['speed_kmh'], '속도', 5, 120)
        if part['vkt_share'] == 0: continue
        matches = []
        for row in factors:
            if (row['vehicle_type'], row['fuel'], row['pollutant']) != (cohort['vehicle_type'], cohort['fuel'], pollutant): continue
            if not row['model_start'] <= cohort['model_month'] <= row['model_end']: continue
            lo, hi = row['speed_min_kmh'], row['speed_max_kmh']
            if not (speed >= lo if row['speed_min_inclusive'] else speed > lo): continue
            if not (speed <= hi if row['speed_max_inclusive'] else speed < hi): continue
            lower, upper = row['temperature_min_c'], row['temperature_max_c']
            if (lower is not None or upper is not None) and temperature is None: continue
            if lower is not None and temperature < lower or upper is not None and temperature >= upper: continue
            matches.append(row)
        if len(matches) != 1:
            raise ValueError(f"{cohort['id']} · {pollutant} · {cohort['model_month']} · {speed:g}km/h: 배출계수 또는 기온 조건이 미확보·미지원이거나 중복입니다.")
        row = matches[0]
        value += part['vkt_share'] * row['pm_scale'] * emission_factor(row['formula'], speed)
        used.append(row)
    return value, used


def evaluate_cohorts(cohorts, factors, *, inventory_year, assumptions_confirmed):
    """Distance × speed-bin EF × deterioration × pollutant-specific device factor."""
    if assumptions_confirmed is not True:
        raise ValueError('관측·지역 평균·정책 주행 가정과 계산 범위를 확인해 주세요.')
    if type(inventory_year) is not int or not 1900 <= inventory_year <= 2100:
        raise ValueError('평가연도를 확인하세요.')
    if not isinstance(cohorts, list) or not 1 <= len(cohorts) <= 1000:
        raise ValueError('차량군을 1~1,000개 입력하세요.')
    _validate_factors(factors)
    rows, ids, notes = [], set(), []
    for c in cohorts:
        if not isinstance(c, dict) or not isinstance(c.get('id'), str) or not c['id'].strip() or c['id'] in ids:
            raise ValueError('차량군 식별자가 비어 있거나 중복됐습니다.')
        ids.add(c['id'])
        if c.get('activity_reference_provenance'):
            from .vehicle_activity import validate_reference
            validate_reference(c,inventory_year)
        if c.get('speed_profile_provenance'):
            from .traffic_speed import validate_cohort_profile
            validate_cohort_profile(c)
            if int(c['speed_profile_provenance']['inputs']['evaluation_start'][:4])!=inventory_year:
                raise ValueError('속도 전용의 평가 기간과 열화 평가연도가 다릅니다.')
        _month(c['model_month'])
        for key in ('activity_basis', 'assumption_note', 'device_basis'):
            if not isinstance(c.get(key), str) or not c[key].strip() or len(c[key]) > 4000:
                raise ValueError('주행·장치·정책 조건의 근거 또는 가정이 필요합니다.')
        reference = _number(c['reference_total_vkt_km'], '기준 총 VKT', 0, 1e15)
        policy = _number(c['policy_total_vkt_km'], '정책 총 VKT', 0, 1e15)
        controls = c['device_reduction_fraction']
        if not isinstance(controls, dict) or set(controls) != set(POLLUTANTS):
            raise ValueError('NOx와 PM2.5의 장치 저감률을 각각 명시하세요.')
        for p in POLLUTANTS:
            device = _number(controls[p], p+' 장치 저감률', 0, 1)
            ef_ref, ref_sources = weighted_factor(c, factors, p, c['reference_speed_bins'])
            ef_pol, pol_sources = weighted_factor(c, factors, p, c['policy_speed_bins'])
            df = deterioration(c['vehicle_type'], c['fuel'], c['model_month'], inventory_year, p)
            ref_kg, pol_kg = [v * ef * df * (1-device) / 1000 for v,ef in [(reference,ef_ref),(policy,ef_pol)]]
            if not all(math.isfinite(v) for v in (ref_kg, pol_kg)):
                raise ValueError('배출 계산이 수치 범위를 벗어났습니다.')
            rows.append(dict(id=c['id'],pollutant=p,reference_kg=ref_kg,policy_kg=pol_kg,reduction_kg=ref_kg-pol_kg,
                reference_weighted_ef_g_km=ef_ref,policy_weighted_ef_g_km=ef_pol,deterioration_multiplier=df,
                factor_ids=sorted({r['id'] for r in ref_sources+pol_sources}),
                source_pages=sorted({r['source_page'] for r in ref_sources+pol_sources}),
                source_sha256=sorted({r['source_sha256'] for r in ref_sources+pol_sources})))
        notes.extend([c['activity_basis'],c['assumption_note'],c['device_basis']])
        if c['fuel']=='cng': notes.append('CNG 열화계수는 미확보로 1을 가정했습니다.')
    totals={p:{k:math.fsum(r[k] for r in rows if r['pollutant']==p) for k in ('reference_kg','policy_kg','reduction_kg')} for p in POLLUTANTS}
    notes.extend(['차령은 평가연도−제작연도로 근사했습니다. 열화 규칙: CAPSS VII PDF176~177.',
                  '제작 2000년 이전에는 편람 설명에 따라 추가 열화를 적용하지 않았습니다.',
                  '속도별 비중은 VKT 가중치입니다. 시간·지점 단순 빈도와 다릅니다.',
                  '방법 전용 조건부 계산이며 CAPSS2023 공식 재고 재현·실제 정책 인과효과 검증이 아닙니다.'])
    return dict(version=VERSION,scope='hot_tailpipe_only',status='conditional',policy_effect_validated=False,
        inventory_year=inventory_year,cohorts=deepcopy(cohorts),rows=rows,totals=totals,
        assumptions=list(dict.fromkeys(notes)),excluded_components=EXCLUDED.copy(),
        ambient_pm25_change=None,health_benefit=None)
