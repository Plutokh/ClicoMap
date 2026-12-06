"""Equal-heat boiler alternatives and independent particulate accounting boundaries."""

from math import isfinite

from .policy_workspace import _room


KIND = 'wood_heating'
NAMES = {'pellet':'펠릿 보일러', 'electric':'전기 난방'}
FACTORS = {'wood_factor': 4.16, 'pellet_factor': 2.63}
# Tested primary stack emissions in g per kg fuel. NO is reported as NO by both studies.
JOINT_FACTORS = {'PM10':(6.53,3.41),'CO':(175.49,161.51),'NO':(1.58,13.67),
                 'SO₂':(.15,.19),'TVOC':(48.02,45.22),'NH₃':(.02,.02),'BC':(1.68,.78)}
PELLET_MIN_LHV = 16.5
WOOD_DRY_LHV = (18.5+19.0)/2  # Midpoint of the dry firewood range in VTT Annex 10.
WATER_HEAT_PER_PERCENT = .02443
WOOD_MOISTURE_CEILINGS = {'A1':20.,'A2':25.}
K2DE = {'model':'K-2DE','heating_kw':22.5,'hhv_efficiency_pct':84.2,'deployment_price_krw':5_407_000}
FIELDS = {
    'place': ('대상 지역',''), 'stoves': ('기존 장작난로 수','대'), 'households': ('동일 조건 적용 전환 가구','가구'),
    'wood_kg': ('가구당 기준 장작 사용량','kg'), 'base_hours': ('가구당 기준 장작 가동시간','시간'),
    'feed': ('장작 시간당 투입량','kg/시간'), 'wood_lhv': ('장작 사용 상태의 순발열량','MJ/kg'),
    'wood_moisture_wet': ('장작 습량 기준 함수율','%'),
    'wood_eta': ('장작난로 순발열량 기준 효율','%'), 'pellet_lhv': ('펠릿 수령 상태의 순발열량','MJ/kg'),
    'pellet_eta': ('펠릿 보일러 순발열량 기준 효율','%'),
    'pellet_hhv': ('펠릿 수령 상태의 총발열량','MJ/kg'), 'electric_cop': ('전기 난방 유효 COP',''),
    'retained_kg': ('가구당 추운 날 남기는 장작','kg'), 'cold_days': ('장작 보조 사용 일수','일'),
    'cold_hours': ('추운 날 하루 장작 가동시간','시간/일'), 'cold_feed': ('추운 날 시간당 장작 투입량','kg/시간'),
    'retained_pct': ('장작으로 계속 공급할 유효열 비율','%'), 'wood_factor': ('장작난로 PM2.5 계수','g/kg'),
    'pellet_factor': ('펠릿 보일러 PM2.5 계수','g/kg'), 'grid_factor': ('소비단 전력 PM2.5 계수','g/kWh'),
    'pellet_aux': ('가구당 펠릿 보일러 보조전력','kWh'), 'wood_price': ('장작 단가','원/kg'),
    'pellet_price': ('펠릿 단가','원/kg'), 'electric_price': ('추가 전력 유효단가','원/kWh'),
    'pellet_capex': ('가구당 펠릿 보일러 설치비','원'), 'electric_capex': ('가구당 전기 난방기 설치비','원'),
    'wiring': ('가구당 별도 전기 배선 증설비','원'), 'volume': ('실내 체적','m³'),
    'indoor_hours': ('동일한 실내 비교 시간','시간'), 'initial': ('공통 초기 실내 PM2.5','µg/m³'),
    'outside': ('공통 외기 PM2.5','µg/m³'), 'air': ('공통 환기율','회/시간'),
    'penetration': ('공통 외기 입자 통과율','%'), 'deposition': ('공통 입자 침착률','회/시간'),
    'source_before': ('기준 실내 PM2.5 발생률','µg/시간'), 'source_after': ('대안 실내 PM2.5 발생률','µg/시간'),
}
INDOOR = ('volume','indoor_hours','initial','outside','air','penetration','deposition','source_before','source_after')
RANGES = {**dict.fromkeys(('stoves','households'),(0,1e7)), **dict.fromkeys(('wood_lhv','pellet_lhv','pellet_hhv'),(.01,35)),
          'wood_moisture_wet':(0,70),
          **dict.fromkeys(('wood_eta','pellet_eta'),(.01,100)), **dict.fromkeys(('retained_pct','penetration'),(0,100)),
          'electric_cop':(.01,12),'cold_hours':(0,24),'cold_days':(0,366),'base_hours':(0,8760),
          'volume':(.1,1e7),'indoor_hours':(.01,24),'air':(0,100),'deposition':(0,100)}


def validate_number(key, value):
    low, high = RANGES.get(key,(0,1e12))
    if type(value) not in (int,float) or not isfinite(value) or not low<=value<=high:
        raise ValueError(f'{FIELDS[key][0]}의 입력 범위와 단위를 확인해 주세요.')
    if key in ('stoves','households','cold_days') and value != int(value):
        raise ValueError(f'{FIELDS[key][0]}은 정수로 입력해 주세요.')


def _activity(fields):
    if 'wood_kg' in fields:
        return fields['wood_kg']
    if {'base_hours','feed'}<=fields.keys():
        return fields['base_hours']*fields['feed']
    return None


def wood_lhv_from_moisture(wet_pct):
    validate_number('wood_moisture_wet',wet_pct)
    return WOOD_DRY_LHV*(1-wet_pct/100)-WATER_HEAT_PER_PERCENT*wet_pct


def uses_pellet_model_efficiency(fields):
    return fields.get('pellet_model_ref') and 'pellet_eta' not in fields


def _retained(fields, base_kg):
    if not fields.get('retain'):
        return 0.
    if 'retained_kg' in fields:
        mass = fields['retained_kg']
    elif 'retained_pct' in fields:
        mass = base_kg*fields['retained_pct']/100
    elif {'cold_days','cold_hours','cold_feed'}<=fields.keys():
        mass = fields['cold_days']*fields['cold_hours']*fields['cold_feed']
    else:
        return None
    if mass>base_kg:
        raise ValueError('같은 기간에 남겨 쓰는 장작량이 기준 사용량을 넘습니다. 기간과 가구당 투입량을 확인해 주세요.')
    if 'base_hours' in fields and {'cold_days','cold_hours'}<=fields.keys() and fields['cold_days']*fields['cold_hours']>fields['base_hours']:
        raise ValueError('추운 날 장작 가동시간이 기준 기간의 가동시간을 넘습니다.')
    return mass


def compare(fields):
    """Preserve heating service, then calculate independently available endpoints."""
    for key in FIELDS.keys() & fields.keys():
        if key!='place':
            validate_number(key,fields[key])
    if 'pellet_hhv' in fields and 'pellet_lhv' in fields and fields['pellet_hhv']<fields['pellet_lhv']:
        raise ValueError('같은 펠릿의 총발열량이 순발열량보다 작습니다. 두 값의 단위와 연료 상태를 확인해 주세요.')
    wood = _activity(fields)
    baseline = (wood*fields['wood_factor']/1000 if wood is not None and 'wood_factor' in fields else None)
    cost0 = wood*fields['wood_price'] if wood is not None and 'wood_price' in fields else None
    unit_heat = fields['wood_lhv']*fields['wood_eta']/360 if {'wood_lhv','wood_eta'}<=fields.keys() else None
    heat = wood*unit_heat if wood is not None and unit_heat is not None else None
    retained = _retained(fields,wood) if wood is not None else None
    project = {}
    if 'electric_capex' in fields and (not fields.get('include_wiring') or 'wiring' in fields):
        project['electric'] = fields['electric_capex'] + (fields['wiring'] if fields.get('include_wiring') else 0)
    if 'pellet_capex' in fields:
        project['pellet'] = fields['pellet_capex']
    work = dict(wood=wood,baseline=baseline,base_cost=cost0,heat=heat,retained=retained,
                arms={},full={},project=project,indoor=_indoor(fields))
    if wood is None or retained is None:
        return work
    work['arms'] = _arms(fields,wood-retained,unit_heat)
    if retained:
        work['full'] = _arms(fields,wood,unit_heat,include_pellet_aux=False)
    return work


def _arms(fields, displaced, unit_heat, *, include_pellet_aux=True):
    heat = displaced*unit_heat if unit_heat is not None else None
    heater_factor = fields.get('wood_factor')
    avoided = displaced*heater_factor/1000 if heater_factor is not None else None
    mass = heat*360/(fields['pellet_lhv']*fields['pellet_eta']) if heat is not None and {'pellet_lhv','pellet_eta'}<=fields.keys() else None
    if heat is not None and uses_pellet_model_efficiency(fields) and 'pellet_hhv' in fields:
        mass = heat*360/(fields['pellet_hhv']*K2DE['hhv_efficiency_pct'])
    electricity = heat/fields['electric_cop'] if heat is not None and 'electric_cop' in fields else None
    pellet_emitted = mass*fields['pellet_factor']/1000 if mass is not None and 'pellet_factor' in fields else None
    pellet_aux = fields.get('pellet_aux') if include_pellet_aux else None
    old_cost = displaced*fields['wood_price'] if 'wood_price' in fields else None
    power_price = fields.get('electric_price')
    if not displaced:
        electricity, mass, pellet_emitted = 0.,0.,0.
        pellet_aux = 0.
    arms = {}
    for alt in fields['alternatives']:
        if alt=='electric':
            emissions, power, fuel_cost = 0.,electricity,0.
        else:
            emissions, power = pellet_emitted,pellet_aux
            fuel_cost = mass*fields['pellet_price'] if mass is not None and 'pellet_price' in fields else None
        site = avoided-emissions if avoided is not None and emissions is not None else None
        grid = 0. if power==0 else power*fields['grid_factor']/1000 if power is not None and 'grid_factor' in fields else None
        added_cost = fuel_cost + power*power_price if fuel_cost is not None and power is not None and power_price is not None else None
        if power==0 and fuel_cost is not None:
            added_cost = fuel_cost
        arms[alt] = dict(heat=heat,displaced=displaced,mass=mass if alt=='pellet' else None,power=power,
                         avoided=avoided,emitted=emissions,site=site,grid=grid,
                         net=site-grid if site is not None and grid is not None else None,
                         fuel_cost=fuel_cost,added_cost=added_cost,
                         savings=old_cost-added_cost if old_cost is not None and added_cost is not None else None)
    return arms


def _indoor(fields):
    if not fields.get('indoor_alt') or not set(INDOOR)<=fields.keys():
        return None
    shared = fields['air']*fields['penetration']/100*fields['outside']
    loss = fields['air']+fields['deposition']
    t, v = fields['indoor_hours'], fields['volume']
    forcing = [shared+fields[key]/v for key in ('source_before','source_after')]
    base, alt = (_room(fields['initial'], value, loss, t)['mean'] for value in forcing)
    return dict(shared=shared,loss=loss,forcing=forcing,base=base,alt=alt,reduction=base-alt,integral=(base-alt)*t)
