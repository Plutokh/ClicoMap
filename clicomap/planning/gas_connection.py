"""Compare residential connections and insulation on explicit cost and heat scopes."""

from math import isfinite


KIND = 'gas_connection'
JECHON = '43150'
ORDINANCE_CAP = 1_500_000
ORDINANCE_SHARE = .5
FIELDS = {
    'place':('대상 지역',''), 'connected_buildings':('기존 가스 연결 건물','동'),
    'homes':('신규 연결 가구','가구'), 'revised_homes':('변경안 신규 연결 가구','가구'),
    'insulated':('단열 시공 가구','가구'), 'vacant':('단열 대상 중 공실','가구'),
    'shared':('신규 구간 공용 배관 고정비','원'), 'revised_shared':('변경안 공용 배관 고정비','원'),
    'in_home':('가구당 가스 인입 개별 공사비','원'), 'ins_capex':('가구당 단열 공사비','원'),
    'gas_opex':('공용 배관 연간 유지관리비','원/년'), 'ins_opex':('가구당 단열 연간 유지관리비','원/년'),
    'eligible_charge':('적격 가구당 추가 시설분담금','원'), 'eligible_homes':('조례 적용 가정 가구 수','가구'),
    'awarded':('가스 연결 확정 시 지원 총액','원'), 'ins_awarded':('단열 확정 지원 총액','원'),
    'occupied_heat':('거주 가구당 연간 유효 난방열','kWh/년'), 'vacant_heat':('빈집 가구당 연간 유효 난방열','kWh/년'),
    'loss':('단열 후 난방열 감소율','%'), 'old_eta':('기존 난방 효율','%'), 'gas_eta':('도시가스 보일러 효율','%'),
    'old_price':('기존 난방 연료 사용량 단가','원/kWh'), 'gas_price':('가스 연료 사용량 단가','원/MJ'),
}
COUNTS = frozenset(('connected_buildings','homes','revised_homes','insulated','vacant','eligible_homes'))


def validate(key, value):
    low, high = ((1,100) if key in ('old_eta','gas_eta') else (0,100) if key=='loss'
                 else (0,1_000_000) if key in COUNTS else (0,10**12))
    if (type(value) not in (int,float) or not isfinite(value) or not low<=value<=high
            or key in COUNTS and value!=int(value)):
        raise ValueError(FIELDS[key][0]+'의 범위와 단위를 확인해 주세요.')


def assess(fields):
    for key in (FIELDS.keys() & fields.keys())-{'place'}:
        validate(key,fields[key])
    n, alt, insulated, empty = (fields.get(key) for key in ('homes','revised_homes','insulated','vacant'))
    if insulated is not None and empty is not None and empty>insulated:
        raise ValueError('공실 수는 단열 시공 가구 수 이하여야 합니다.')
    if n is not None and fields.get('eligible_homes',0)>n:
        raise ValueError('조례 적용 가정 가구 수는 기준안 신규 연결 가구 수 이하여야 합니다.')
    if fields.get('same_homes') and n is not None and insulated is not None and n!=insulated:
        raise ValueError('같은 가구를 비교하려면 기준안 신규 연결 가구 수와 단열 시공 가구 수가 같아야 합니다.')

    fixed, individual = fields.get('shared'), fields.get('in_home')
    alt_fixed = fields.get('revised_shared',fixed if fields.get('same_pipe') else None)
    split = fixed/n if fixed is not None and n else None
    alt_split = alt_fixed/alt if alt_fixed is not None and alt else None
    connection = fixed+n*individual if fixed is not None and individual is not None and n else None
    insulation = insulated*fields['ins_capex'] if insulated is not None and 'ins_capex' in fields else None
    ins_opex = insulated*fields['ins_opex'] if insulated is not None and 'ins_opex' in fields else None
    city, house, ins_house = fields.get('awarded'), None, None
    ceiling = None
    if fields.get('ordinance') and {'eligible_charge','eligible_homes'}<=fields.keys() and n is not None:
        ceiling = min(fields['eligible_charge']*ORDINANCE_SHARE,ORDINANCE_CAP)*fields['eligible_homes']
        if connection is not None and fields['eligible_charge']*fields['eligible_homes']>connection:
            raise ValueError('지원 산정에 쓰는 추가 시설분담금 합계가 확인한 주민 공사비보다 큽니다. 같은 비용 항목인지 확인해 주세요.')
    if connection is not None and city is not None:
        if city>connection:
            raise ValueError('가스 연결 확정 지원 총액은 기준안 주민 공사비를 넘을 수 없습니다.')
        house = connection-city
    if insulation is not None and 'ins_awarded' in fields:
        if fields['ins_awarded']>insulation:
            raise ValueError('단열 확정 지원 총액은 단열 공사비를 넘을 수 없습니다.')
        ins_house = insulation-fields['ins_awarded']

    occupied = insulated-empty if insulated is not None and empty is not None else None
    heat = None
    if occupied is not None and (not occupied or 'occupied_heat' in fields) and (not empty or 'vacant_heat' in fields):
        heat = occupied*fields.get('occupied_heat',0)+empty*fields.get('vacant_heat',0)
    reduced = heat*fields['loss']/100 if heat is not None and 'loss' in fields else None
    old_unit = fields['old_price']/(fields['old_eta']/100) if {'old_price','old_eta'}<=fields.keys() else None
    gas_unit = fields['gas_price']*3.6/(fields['gas_eta']/100) if {'gas_price','gas_eta'}<=fields.keys() else None
    old = heat*old_unit if heat is not None and old_unit is not None else None
    gas = heat*gas_unit if heat is not None and gas_unit is not None and fields.get('same_homes') and n else None
    both = (heat-reduced)*gas_unit if gas is not None and reduced is not None else None
    house_min = connection-ceiling if connection is not None and ceiling is not None and city is None else None
    return dict(split=split,alt_split=alt_split,alt_fixed=alt_fixed,connection=connection,insulation=insulation,ins_opex=ins_opex,
                ceiling=ceiling,house=house,house_min=house_min,ins_house=ins_house,occupied=occupied,heat=heat,reduced=reduced,
                old=old,ins_saving=reduced*old_unit if reduced is not None and old_unit is not None else None,
                gas=gas,both=both)
