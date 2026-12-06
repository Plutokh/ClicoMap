"""Monthly compost and air scrubber accounting with explicit physical boundaries."""

from math import isfinite

from .field_costs import capital_recovery_factor


INPUTS = {
    'mass': ('월 퇴비량', '톤/월'),
    'moisture': ('완성 퇴비 수분율', '%'),
    'in_c': ('세정탑 유입 NH3 농도', 'mg/m³'),
    'out_c': ('세정탑 유출 NH3 농도', 'mg/m³'),
    'in_q': ('세정탑 유입 풍량', 'm³/시간'),
    'out_q': ('세정탑 유출 풍량', 'm³/시간'),
    'hours': ('월 대표 가동시간', '시간/월'),
    'capture': ('시설 포집률', '%'),
    'capex': ('총 설치비', '원'),
    'life': ('설비 수명', '년'),
    'discount': ('실질 할인율', '%'),
    'capital_month': ('월 환산 설치비', '원/월'),
    'other': ('기타 월 운영비', '원/월'),
    'operating_month': ('처리장 월 총운영비', '원/월'),
    'water': ('월 폐수량', 'm³/월'),
    'rate': ('기준 폐수 처리단가', '원/m³'),
    'new_water': ('변경 월 폐수량', 'm³/월'),
    'new_rate': ('변경 폐수 처리단가', '원/m³'),
    'avoided': ('농가 월 회피비용', '원/월'),
    'farm_before': ('농가 기준 월 처리비', '원/월'),
    'farm_after': ('농가 변경 월 처리비', '원/월'),
    'a_c': ('이전 NH3 농도', 'mg/m³'),
    'b_c': ('이후 NH3 농도', 'mg/m³'),
    'a_q': ('이전 풍량', 'm³/시간'),
    'b_q': ('이후 풍량', 'm³/시간'),
    'a_w': ('이전 퇴비 수분율', '%'),
    'b_w': ('이후 퇴비 수분율', '%'),
}
COST = ('capex','life','discount','capital_month','other','operating_month','water','rate','new_water','new_rate')
FARM = ('avoided','farm_before','farm_after')
DUCT = ('in_c','out_c','in_q','out_q','hours','capture')
EVIDENCE = ('a_w','b_w','a_c','b_c','a_q','b_q')


def validate_fields(fields):
    if fields.get('basis') not in (None,'wet','dry') or fields.get('material') not in (None,'raw','finished'):
        raise ValueError('퇴비량의 물질과 중량 기준을 확인해 주세요.')
    for key,(label,unit) in INPUTS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (type(value) not in (int,float) or not isfinite(value) or not 0 <= value <= 1e13
                or unit == '%' and value > 100 or key == 'hours' and value > 744
                or key == 'life' and (type(value) is not int or not 1 <= value <= 50)
                or key in ('in_q','out_q','a_q','b_q') and value == 0
                or key == 'capture' and value < 1e-8 or key == 'mass' and 0 < value < 1e-6):
            raise ValueError(f'{label} 값을 {unit} 단위로 확인해 주세요.')
    if 'capital_month' in fields and 'capex' in fields:
        raise ValueError('이미 월 환산한 설치비와 총 설치비 중 하나를 선택해 주세요.')
    if {'operating_month','other'} <= fields.keys() or 'avoided' in fields and {'farm_before','farm_after'} & fields.keys():
        raise ValueError('같은 비용을 합계와 구성 항목으로 중복 입력했습니다. 적용할 기준을 알려주세요.')
    if fields.get('basis') == 'wet' and fields.get('moisture') == 100 and fields.get('material') == 'finished':
        raise ValueError('완성 퇴비의 수분율이 100%이면 건조 중량이 없습니다. 측정 기준을 확인해 주세요.')


def dry_output(fields):
    if fields.get('material') != 'finished' or fields.get('mass') is None:
        return None
    mass = fields['mass']
    if fields.get('basis') == 'dry':
        return mass
    if fields.get('basis') == 'wet' and 'moisture' in fields:
        return mass * (1 - fields['moisture']/100)
    return None


def duct_mass(fields):
    work = {}
    # mg/m³ times m³/hour is mg/hour, converted to g/hour.
    for side in ('in','out'):
        if f'{side}_c' in fields and f'{side}_q' in fields:
            work[f'{side}_g_h'] = fields[f'{side}_c'] * fields[f'{side}_q'] / 1000
    if not fields.get('duct_pair') or not {'in_g_h','out_g_h'} <= work.keys():
        return work
    work['removed_g_h'] = work['in_g_h'] - work['out_g_h']
    if 'hours' not in fields or not fields.get('representative'):
        return work
    work['duct_kg'] = work['removed_g_h'] * fields['hours'] / 1000
    # Infer facility loads only with a matched generation and stable bypass boundary.
    if 'capture' in fields and fields.get('facility_basis'):
        inlet = work['in_g_h'] * fields['hours'] / 1000
        work['before_kg'] = inlet / (fields['capture']/100)
        work['bypass_kg'] = work['before_kg'] - inlet
        work['after_kg'] = work['bypass_kg'] + work['out_g_h'] * fields['hours'] / 1000
        work['facility_kg'] = work['duct_kg']
    return work


def monthly_cost(fields):
    work = {}
    if 'capital_month' in fields:
        work['capital'] = fields['capital_month']
    elif {'capex','life','discount'} <= fields.keys():
        work['crf'] = capital_recovery_factor(fields['life'],fields['discount']/100)
        work['capital'] = fields['capex'] * work['crf'] / 12
    for slot, volume, price in (('wastewater','water','rate'),('new_wastewater','new_water','new_rate')):
        if slot.startswith('new') and not {volume,price} & fields.keys():
            continue
        v = fields.get(volume,fields.get('water'))
        p = fields.get(price,fields.get('rate'))
        if v is not None and p is not None:
            work[slot] = dict(volume=v,rate=p,cost=v*p)
    for slot, key in (('operating','wastewater'),('new_operating','new_wastewater')):
        if key in work and 'other' in fields:
            work[slot] = fields['other'] + work[key]['cost']
    if 'operating_month' in fields:
        work['operating'] = fields['operating_month']
        if 'wastewater' in work and work['operating'] < work['wastewater']['cost']:
            raise ValueError('폐수 포함 월 운영비가 같은 달의 폐수 처리비보다 작습니다.')
        if {'wastewater','new_wastewater'} <= work.keys():
            work['new_operating'] = work['operating'] - work['wastewater']['cost'] + work['new_wastewater']['cost']
    for slot, key in (('facility','operating'),('new_facility','new_operating')):
        if key in work and 'capital' in work:
            work[slot] = work['capital'] + work[key]
    if {'wastewater','new_wastewater'} <= work.keys():
        work['wastewater_delta'] = work['new_wastewater']['cost'] - work['wastewater']['cost']
    if 'avoided' in fields:
        work['farm_avoided'] = fields['avoided']
    elif {'farm_before','farm_after'} <= fields.keys():
        work['farm_avoided'] = fields['farm_before'] - fields['farm_after']
    return work


def moisture_comparison(fields):
    work = {}
    if {'a_w','b_w'} <= fields.keys():
        work['water_gap'] = fields['b_w'] - fields['a_w']
    for side in ('a','b'):
        if f'{side}_c' in fields and f'{side}_q' in fields:
            work[f'{side}_g_h'] = fields[f'{side}_c'] * fields[f'{side}_q'] / 1000
    if fields.get('period_pair') and work.get('water_gap') == 0 and {'a_g_h','b_g_h'} <= work.keys():
        work['matched_rate_gap'] = work['b_g_h'] - work['a_g_h']
    return work


def assess(fields):
    validate_fields(fields)
    dry = dry_output(fields)
    duct = duct_mass(fields)
    cost = monthly_cost(fields)
    normalized = {}
    if dry:
        for key in ('duct_kg','facility_kg'):
            if key in duct:
                normalized[key] = duct[key]/dry
        for key in ('capital','facility','new_facility','wastewater_delta'):
            if key in cost:
                normalized[key] = cost[key]/dry
    return dict(dry_t=dry,duct=duct,cost=cost,evidence=moisture_comparison(fields),per_dry_t=normalized)
