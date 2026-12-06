"""Calculate same-period transit demand and road exhaust balances."""

from math import isfinite

ALTERNATIVES = {'bus': '버스 증차', 'fare': '환승 할인'}
PERIODS = {'commute': '평일 출퇴근', 'other': '평일 그 외', 'weekend': '주말'}
TOTAL = {'total': '평가기간 합계'}
SHIFT_INPUTS = {
    'shift_trips': ('환승 할인 이용 인통행', '인통행'),
    'shift_existing': ('기존 대중교통 비중', '%'),
    'shift_car_share': ('나머지 중 승용차 전환 비중', '%'),
    'shift_occupancy': ('전환 전 승용차 평균 탑승 인원', '명/대'),
}
EMISSION_INPUTS = {
    'car_km': ('줄어든 승용차 주행거리', 'km'),
    'bus_km': ('추가 버스 주행거리', 'km'),
    'car_factor': ('승용차 배출계수', 'g/km'),
    'bus_factor': ('버스 배출계수', 'g/km'),
}
ACTIVITY_INPUTS = {
    'car_trip_km': ('대체 차량통행당 평균 회피거리', 'km/건'),
    'bus_runs': ('추가 버스 운행 횟수', '회'),
    'bus_run_km': ('추가 버스 운행당 거리', 'km/회'),
}
COST_INPUTS = {f'cost_{key}': label+' 지출' for key,label in ALTERNATIVES.items()}


def trip_fields(periods):
    """Keep disjoint time bands separate from a directly supplied whole-period total."""
    bands = PERIODS if periods else TOTAL
    return {f'trip_{name}_{band}': (action, label)
            for name, action in ALTERNATIVES.items() for band, label in bands.items()}


def _validate_scope(fields):
    if not isinstance(fields.get('region_name'), str) or not fields['region_name'].strip():
        raise ValueError('두 대안의 공통 대상 지역을 알려주세요.')
    years = fields.get('years')
    if type(years) is not int or not 1 <= years <= 49:
        raise ValueError('두 대안의 공통 평가 기간을 정수 연수로 알려주세요.')


def assess(fields):
    _validate_scope(fields)
    periods = fields.get('periods')
    if periods not in (None, [], list(PERIODS.values())):
        raise ValueError('평일 출퇴근·평일 그 외·주말을 같은 기준으로 나눠주세요.')

    wanted = trip_fields(periods)
    actual = {key: value for key, value in fields.items() if key.startswith('trip_')}
    if actual.keys() != wanted.keys():
        raise ValueError('선택한 기간 구분의 승용차 대체 차량통행 건수를 대안별로 알려주세요.')
    if any(type(value) is not int or not 0 <= value <= 10**11 for value in actual.values()):
        raise ValueError('승용차 대체 차량통행 건수는 0 이상의 정수여야 합니다.')
    bands = PERIODS if periods else TOTAL
    totals = {name: sum(actual[f'trip_{name}_{band}'] for band in bands) for name in ALTERNATIVES}
    rows = [{'기간 구분': label, **{action: actual[f'trip_{name}_{band}'] for name, action in ALTERNATIVES.items()}}
            for band, label in bands.items()]
    return totals, rows


def validate_amount(key, value):
    if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 10**11:
        raise ValueError('통행량·거리·계수는 0 이상의 유한한 수로 알려주세요.')
    if (key=='shift_trips' or key.endswith('_bus_runs')) and int(value)!=value:
        raise ValueError('이용 인통행과 추가 버스 운행 횟수는 0 이상의 정수로 알려주세요.')
    if key in ('shift_existing','shift_car_share') and value>100:
        raise ValueError('통행 비중은 0~100% 범위로 알려주세요.')
    if key=='shift_occupancy' and value<1:
        raise ValueError('승용차 평균 탑승 인원은 운전자를 포함한 대당 1명 이상으로 알려주세요.')


def estimate_shift(fields):
    _validate_scope(fields)
    for key in SHIFT_INPUTS:
        validate_amount(key,fields.get(key))
    count, existing, car_share, occupancy = (fields[key] for key in SHIFT_INPUTS)
    remaining = count*(1-existing/100)
    car_people = remaining*car_share/100
    baseline = count*(car_share/100)/occupancy
    displaced = car_people/occupancy
    return {'remaining':remaining,'car_people':car_people,'baseline':baseline,
            'displaced':displaced,'difference':displaced-baseline}


def estimate_shift_range(fields):
    """Use conditional extrema for a bounded but unspecified car-origin share."""
    _validate_scope(fields)
    low, high=fields.get('shift_car_share_range',(0,100))
    for value in (low,high):
        validate_amount('shift_car_share',value)
    if low>high:
        raise ValueError('승용차 전환 비중의 하한은 상한 이하여야 합니다.')
    endpoints=[estimate_shift({**fields,'shift_car_share':value}) for value in (low,high)]
    return {'share':[low,high], 'remaining':endpoints[0]['remaining'],
            'displaced':[n['displaced'] for n in endpoints],
            'difference':sorted(n['difference'] for n in endpoints)}


def budget_comparison(fields, totals):
    """Compare scenarios at their stated costs, without scaling demand to fit a budget."""
    if not any(key in fields for key in COST_INPUTS):
        return None
    limit = fields.get('budget_krw')
    rows = {}
    for key,label in ALTERNATIVES.items():
        value = fields.get('cost_'+key)
        if value is not None and (type(value) not in (int,float) or not isfinite(value) or not 0<=value<=1e13):
            raise ValueError(label+' 지출을 원 단위로 확인해 주세요.')
        remaining = limit-value if limit is not None and value is not None else None
        rows[key] = dict(action=label,cost=value,remaining=remaining,
                         feasible=remaining>=0 if remaining is not None else None,
                         unit_cost=value/totals[key] if value is not None and totals[key]>0 else None)
    eligible = [key for key,row in rows.items() if row['feasible'] is True]
    status = 'missing' if any(row['feasible'] is None for row in rows.values()) else 'eligible' if eligible else 'none'
    best = [key for key in eligible if totals[key]==max(totals[k] for k in eligible)] if status=='eligible' else []
    return dict(status=status,best=best,rows=rows)


def activity_distances(fields):
    """Derive cumulative distance only from same-scope vehicle counts or trips."""
    effective = dict(fields)
    trace = {}
    bands = PERIODS if fields.get('periods') else TOTAL
    for action in ALTERNATIVES:
        prefix = f'emission_{action}_'
        activity = {key:fields[prefix+key] for key in ACTIVITY_INPUTS if prefix+key in fields}
        for key,value in activity.items():
            validate_amount(prefix+key,value)
        if not activity:
            continue
        parts = {}
        keys = [f'trip_{action}_{band}' for band in bands]
        if prefix+'car_km' not in fields and 'car_trip_km' in activity:
            counts = [fields[key] for key in keys] if all(key in fields for key in keys) else []
            if any(type(count) is not int or not 0<=count<=10**11 for count in counts):
                raise ValueError('대체 차량통행은 0 이상의 정수로 알려주세요.')
            if counts:
                distance = sum(counts)*activity['car_trip_km']
                validate_amount('car_km',distance)
                effective[prefix+'car_km'] = distance
                parts['car'] = dict(counts=counts,distance=distance,mean=activity['car_trip_km'])
        if prefix+'bus_km' not in fields and 'bus_runs' in activity and (
                activity['bus_runs']==0 or 'bus_run_km' in activity):
            run_km = activity.get('bus_run_km',0)
            distance = activity['bus_runs']*run_km
            validate_amount('bus_km',distance)
            effective[prefix+'bus_km'] = distance
            parts['bus'] = dict(count=activity['bus_runs'],distance=distance,mean=run_km)
        if parts:
            trace[action] = parts
    return effective,trace


def emission_keys(fields):
    focus=fields.get('emission_alternative')
    chosen=ALTERNATIVES if focus is None else {focus:ALTERNATIVES[focus]}
    return {f'emission_{action}_{key}':(label,name,unit)
            for action,label in chosen.items() for key,(name,unit) in EMISSION_INPUTS.items()}


def required_emission_keys(fields):
    return {key:info for key,info in emission_keys(fields).items()
            if not key.endswith('_factor') or fields.get(key.removesuffix('_factor')+'_km')!=0}


def positive_threshold_actions(fields):
    """Return alternatives with unknown extra distance and a defined break-even point."""
    return [key for key in ALTERNATIVES if fields.get('emission_alternative') in (None,key)
            and f'emission_{key}_bus_km' not in fields and f'emission_{key}_car_km' in fields
            and (fields[f'emission_{key}_car_km']==0 or f'emission_{key}_car_factor' in fields)
            and fields.get(f'emission_{key}_bus_factor',0)>0]


def exhaust_threshold(fields, action):
    _validate_scope(fields)
    if action not in positive_threshold_actions(fields):
        raise ValueError('손익분기를 계산하려면 승용차 주행거리와 필요한 배출계수가 있어야 합니다.')
    distance=fields[f'emission_{action}_car_km']
    car=fields.get(f'emission_{action}_car_factor',0)
    bus=fields[f'emission_{action}_bus_factor']
    for key,value in (('car_km',distance),('car_factor',car),('bus_factor',bus)):
        validate_amount(key,value)
    return {'avoided':distance*car/1000,'break_even':distance*car/bus}


def exhaust_balance(fields, pollutants):
    _validate_scope(fields)
    if fields.get('emission_species') not in pollutants or fields.get('emission_alternative') not in (None,*ALTERNATIVES):
        raise ValueError('비교 대안과 계수의 대상 물질을 확인해 주세요.')
    for key in required_emission_keys(fields).keys() | (emission_keys(fields).keys() & fields.keys()):
        validate_amount(key,fields.get(key))
    rows = {}
    for action,label in ALTERNATIVES.items():
        if fields.get('emission_alternative') not in (None,action):
            continue
        v_car, v_bus, f_car, f_bus = (fields.get(f'emission_{action}_{key}') for key in EMISSION_INPUTS)
        avoided, added = (v_car*f_car/1000 if v_car else 0), (v_bus*f_bus/1000 if v_bus else 0)
        rows[action] = {'label':label,'avoided':avoided,'added':added,'net':avoided-added,
                        'break_even':avoided*1000/f_bus if f_bus else None}
    return rows
