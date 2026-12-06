"""Compare equal electrical service to market stalls and reconcile fuel receipts."""

from math import isfinite


SPECS = {
    'sites': ('전환 노점 수', '곳', 10_000),
    'days': ('연간 개장일', '일', 366),
    'earlier_days': ('비교 기준 개장일', '일', 366),
    'load': ('노점당 하루 공급 전력량', 'kWh/곳·일', 10_000),
    'wire_quote': ('노점당 일회 인입 견적', '원/곳', 1e10),
    'rental': ('노점당 하루 배터리 임차료', '원/곳·일', 1e9),
    'rate': ('공통 전기 사용 단가', '원/kWh', 1e6),
    'wire_rate': ('인입안 전기 사용 단가', '원/kWh', 1e6),
    'battery_rate': ('배터리 충전 단가', '원/kWh', 1e6),
    'efficiency': ('충전계량기에서 노점까지 효율', '%', 100),
    'wire_monthly': ('인입안 전체 월 기본요금', '원/월', 1e10),
    'battery_monthly': ('배터리안 전체 월 기본요금', '원/월', 1e10),
    'wire_months': ('인입안 계약 개월 수', '개월', 12),
    'battery_months': ('배터리안 계약 개월 수', '개월', 12),
    'lpg': ('노점당 하루 LPG 사용량', 'kg/곳·일', 1e4),
    'charcoal': ('노점당 하루 숯 사용량', 'kg/곳·일', 1e4),
    'lpg_factor': ('LPG 연소 배출계수', 'g/kg', 1e5),
    'charcoal_factor': ('숯 연소 배출계수', 'g/kg', 1e5),
    'grid_factor': ('소비단 전기 배출계수', 'g/kWh', 1e5),
    'replaced': ('기존 연료 대체율', '%', 100),
    'purchases': ('같은 기간 연료 구매량', 'kg', 1e9),
    'opening': ('연료 시작 재고', 'kg', 1e9),
    'closing': ('연료 종료 재고', 'kg', 1e9),
    'returns': ('연료 반품·외부 이전량', 'kg', 1e9),
    'other': ('다른 용도 사용량', 'kg', 1e9),
    'ledger_sites': ('연료 장부의 집계 노점 수', '곳', 10_000),
}
POLLUTANTS = {'PM2.5', 'PM10', 'NOx', 'SO2', 'VOC', 'CO', 'CO2'}
FUELS = {'lpg': 'LPG', 'charcoal': '숯'}


def validate(fields):
    for key,value in fields.items():
        if key in SPECS:
            label,unit,limit = SPECS[key]
            if (type(value) not in (int,float) or not isfinite(value) or not 0 <= value <= limit
                    or unit in ('곳','일','개월') and value % 1
                    or key in ('sites','ledger_sites','efficiency') and not value):
                raise ValueError(f'{label}({unit})의 범위를 확인해 주세요.')
        elif key in ('region','region_name'):
            if not isinstance(value,str) or not value.strip():
                raise ValueError('검토 지역을 확인해 주세요.')
        elif key in ('focus','ledger_fuel','pollutant','fees'):
            options = {'focus': ('cost','days','ledger','emissions'), 'ledger_fuel': FUELS,
                       'pollutant': POLLUTANTS, 'fees': ('separate','include')}
            if not isinstance(value,str) or value not in options[key]:
                raise ValueError('검토할 지표와 적용 범위를 확인해 주세요.')
        elif key not in ('rental_includes_charge','needs_emissions') or type(value) is not bool:
            raise ValueError('지원되는 야시장 입력을 확인해 주세요.')
    if fields.get('rental_includes_charge') and fields.get('battery_monthly',0):
        raise ValueError('충전비 포함 임차료와 별도 배터리안 기본료가 겹치는지 확인해 주세요.')


def _product(a, b):
    return a*b if None not in (a,b) else None


def _sum(*values):
    return sum(values) if None not in values else None


def reconcile_fuel(fields):
    purchased = fields.get('purchases')
    opening,closing,returns,other = (fields.get(key) for key in ('opening','closing','returns','other'))
    used = None
    if fields.get('ledger_fuel') and None not in (purchased,opening,closing,returns,other):
        used = purchased+opening-closing-returns-other
        if used < -1e-8:
            raise ValueError('종료 재고·반품·다른 용도 사용량이 구매량과 시작 재고의 합보다 큽니다.')
        used = max(0, used)
    sites = fields.get('ledger_sites')
    return dict(purchased=purchased,used=used,average=used/sites if used is not None and sites else None)


def annual(fields, days):
    sites = fields.get('sites')
    site_days = _product(sites,days)
    delivered = _product(site_days,fields.get('load'))
    efficiency = fields.get('efficiency')
    charged = delivered/(efficiency/100) if None not in (delivered,efficiency) else None
    wire_rate = fields.get('wire_rate',fields.get('rate'))
    battery_rate = fields.get('battery_rate',fields.get('rate'))
    wire_power = _product(delivered,wire_rate)
    bundled = fields.get('rental_includes_charge')
    battery_power = 0 if bundled else _product(charged,battery_rate) if bundled is False else None
    wire_fixed = _product(sites,fields.get('wire_quote'))
    rental = _product(site_days,fields.get('rental'))
    wire_variable = wire_power
    battery_variable = _sum(rental,battery_power)
    wire_fee = _product(fields.get('wire_monthly'),fields.get('wire_months'))
    battery_fee = 0 if bundled else _product(fields.get('battery_monthly'),fields.get('battery_months'))
    fees = fields.get('fees')
    wire_repeat = wire_variable if fees=='separate' else _sum(wire_variable,wire_fee) if fees=='include' else None
    battery_repeat = battery_variable if fees=='separate' else _sum(battery_variable,battery_fee) if fees=='include' else None
    wire_first = _sum(wire_fixed,wire_repeat)
    battery_first = battery_repeat
    difference = wire_first-battery_first if None not in (wire_first,battery_first) else None
    masses = {fuel:_product(site_days,fields.get(fuel)) for fuel in FUELS}
    fuel_emissions = {fuel:0 if mass==0 else _product(mass,fields.get(fuel+'_factor'))
                      for fuel,mass in masses.items()}
    factor = fields.get('grid_factor')
    before = remaining = avoided = wired_grid = battery_grid = None
    if fields.get('pollutant'):
        if (total := _sum(*fuel_emissions.values())) is not None:
            before = total/1000
            if (replaced := fields.get('replaced')) is not None:
                avoided = before*replaced/100
                remaining = before-avoided
        if factor is not None:
            wired_grid = delivered*factor/1000 if delivered is not None else None
            battery_grid = charged*factor/1000 if charged is not None else None
    return dict(days=days,site_days=site_days,delivered=delivered,charged=charged,wire_rate=wire_rate,
                battery_rate=battery_rate,wire_power=wire_power,battery_power=battery_power,rental=rental,
                wire_fixed=wire_fixed,wire_fee=wire_fee,battery_fee=battery_fee,wire_repeat=wire_repeat,
                battery_repeat=battery_repeat,wire_first=wire_first,battery_first=battery_first,difference=difference,
                masses=masses,before=before,remaining=remaining,avoided=avoided,wired_grid=wired_grid,battery_grid=battery_grid)


def compare(fields):
    validate(fields)
    present = annual(fields,fields.get('days'))
    earlier = annual(fields,fields['earlier_days']) if 'earlier_days' in fields else None
    change = {key: present[key]-earlier[key] for key in ('wire_first','battery_first','avoided','wired_grid','battery_grid')
              if earlier and None not in (earlier[key],present[key])}
    return dict(present=present,earlier=earlier,change=change,ledger=reconcile_fuel(fields))
