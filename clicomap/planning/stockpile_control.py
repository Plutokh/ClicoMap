"""Direct dust and project cost for alternatives on one stockpile site."""

from decimal import Decimal
from math import isfinite


SPECS = {
    'years': ('평가기간','년'),
    'area': ('먼지 노출면적','m²'),
    'dry_mass': ('건조기 기준 직접 PM10','kg/년'),
    'wet_mass': ('다우기 기준 직접 PM10','kg/년'),
    'dry_factor': ('건조기 면적당 직접 PM10','g/m²/년'),
    'wet_factor': ('다우기 면적당 직접 PM10','g/m²/년'),
    'cover_share': ('덮는 부분의 기준 배출 비중','%'),
    'cover_effect': ('덮은 부분의 PM10 저감률','%'),
    'cover_start': ('덮개 초기비','원'),
    'cover_annual': ('덮개 연간 운영비','원/년'),
    'spray_start': ('살수 초기비','원'),
    'spray_annual': ('살수 연간 고정비','원/년'),
    'dry_passes': ('건조기 연간 살수 횟수','회/년'),
    'wet_passes': ('다우기 연간 살수 횟수','회/년'),
    'wet_cut': ('다우기 살수 감회율','%'),
    'wet_target': ('감회 후 다우기 연간 살수 횟수','회/년'),
    'dry_effect': ('건조기 살수 PM10 저감률','%'),
    'wet_effect': ('다우기 살수 PM10 저감률','%'),
    'reduced_effect': ('감회 후 다우기 살수 PM10 저감률','%'),
    'water_amount': ('회당 살수량','m³/회'),
    'operation': ('회당 차량·인력비','원/회'),
    'water_price': ('용수 단가','원/m³'),
    'runoff_share': ('살수량 중 배수처리 비율','%'),
    'runoff_price': ('배수처리 단가','원/m³'),
}
INTEGERS = {'years','dry_passes','wet_passes','wet_target'}
WET_SCHEDULE = ('wet_cut','wet_target')
RATES = {'water_price':737,'runoff_price':490}
RATE_SELECTION = {'water_price':'city_water','runoff_price':'city_sewer'}
MONTHLY_RAIN = (5.7,5.9,8.5,8.2,8.5,9.7,13.7,13.5,11.3,6.4,6.2,4.7)


def in_pohang(fields):
    return '포항시' in fields.get('region','')


def prices(fields):
    return {key:(fields[key] if key in fields else RATES[key]
                 if in_pohang(fields) and fields.get(selection) else None)
            for key,selection in RATE_SELECTION.items()}


def wet_schedule(fields):
    baseline = fields.get('wet_passes')
    if all(key in fields for key in WET_SCHEDULE):
        raise ValueError('다우기 감회율과 감회 후 횟수 중 하나를 알려주세요.')
    if baseline is None:
        return None
    if 'wet_target' in fields:
        target = fields['wet_target']
        if target>baseline:
            raise ValueError('감회 후 다우기 살수 횟수는 기준 횟수 이하여야 합니다.')
        return target
    if 'wet_cut' in fields:
        after = baseline*(100-Decimal(str(fields['wet_cut'])))/100
        if after!=int(after):
            raise ValueError('감회 후 살수 횟수가 정수가 되도록 다우기 감회율을 다시 알려주세요.')
        return int(after)
    return None


def assess(fields):
    for key,(name,unit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if not isfinite(value) or value<0 or unit=='%' and value>100:
            raise ValueError(name+'의 범위를 확인해 주세요.')
        if key in INTEGERS and value!=int(value):
            raise ValueError(name+'을 정수로 입력해 주세요.')
    if fields.get('years',1)==0 or fields.get('area',1)==0:
        raise ValueError('평가기간과 노출면적은 0보다 커야 합니다.')

    horizon = fields.get('years')
    dry,wet = (fields.get(season+'_mass',fields['area']*fields[season+'_factor']/1000
               if 'area' in fields and season+'_factor' in fields else None) for season in ('dry','wet'))
    dry_count,wet_count = (fields.get(key) for key in ('dry_passes','wet_passes'))
    wet_after = wet_schedule(fields)
    for count,key in ((dry_count,'dry_effect'),(wet_count,'wet_effect'),(wet_after,'reduced_effect')):
        if count==0 and fields.get(key,0)>0:
            raise ValueError('살수 횟수가 0회인 기간은 살수의 추가 저감률도 0%로 입력해 주세요.')

    tariff = prices(fields)
    runoff_on = fields.get('runoff',False)
    water,operation = (fields.get(key) for key in ('water_amount','operation'))
    share = fields.get('runoff_share')
    volume = water*share/100 if runoff_on and water is not None and share is not None else None
    runoff_fee = (0 if volume==0 else volume*tariff['runoff_price']
                  if volume is not None and tariff['runoff_price'] is not None else None)
    pass_cost = None
    if operation is not None and water is not None and (water==0 or tariff['water_price'] is not None) and (not runoff_on or runoff_fee is not None):
        pass_cost = operation+(water*tariff['water_price'] if water else 0)+(runoff_fee if runoff_on else 0)
    cover_reduction = None
    if dry is not None and wet is not None and 'cover_share' in fields and 'cover_effect' in fields:
        cover_reduction = (dry+wet)*fields['cover_share']*fields['cover_effect']/10000

    def spray_reduction(wet_effect):
        if dry is not None and wet is not None and 'dry_effect' in fields and wet_effect is not None:
            return (dry*fields['dry_effect']+wet*wet_effect)/100
        return None

    def alternative(start,annual,work,cut):
        total = (fields[start]+horizon*(fields[annual]+work)
                 if horizon and start in fields and annual in fields and work is not None else None)
        cumulative = horizon*cut if horizon and cut is not None else None
        return dict(cost=total,cut=cumulative,unit_cost=total/cumulative if total is not None and cumulative else None)

    def spray_cost(count):
        if dry_count is None or count is None:
            return None
        passes = dry_count+count
        return 0 if passes==0 else passes*pass_cost if pass_cost is not None else None

    return dict(dry=dry,wet=wet,wet_after=wet_after,prices=tariff,volume=volume,runoff_fee=runoff_fee,pass_cost=pass_cost,
                cover=alternative('cover_start','cover_annual',0,cover_reduction),
                spray=alternative('spray_start','spray_annual',spray_cost(wet_count),spray_reduction(fields.get('wet_effect'))),
                reduced=alternative('spray_start','spray_annual',spray_cost(wet_after),
                                    spray_reduction(fields.get('reduced_effect',0 if wet_after==0 and 'wet_target' in fields else None)))
                if any(key in fields for key in WET_SCHEDULE) else None)


def missing(fields,work):
    groups = [
        (('years',),'비교할 기간은 몇 년인가요?'),
        (('dry_passes','wet_passes'),'건조기와 비가 잦은 기간에 연간 몇 회씩 살수할 계획인가요? 두 기간을 겹치지 않게 잡아 주세요.'),
        (('cover_start','cover_annual','spray_start','spray_annual'),
         '덮개와 살수의 초기비, 덮개 연간 운영비, 살수 연간 고정비를 알려주세요. 고정비가 없는 항목은 0원으로 입력할 수 있습니다.'),
        (('water_amount','operation'),'한 번 살수할 때 쓰는 물의 양과 차량·인력비를 알려주세요.'),
        (('water_price',),'용수 단가를 알려주세요. 포항시 전용공업용 급수이며 해당 사용단계가 맞으면 공시 단가를 참고할 수 있습니다.'),
        (('runoff_share',),'살수한 물 중 배수처리할 비율이 얼마인가요? 빗물 자체는 이 물량에서 빼 주세요.'),
        (('runoff_price',),'배수처리 단가를 알려주세요. 포항시 공공하수도 전용공업용 부과가 맞으면 공시 단가를 참고할 수 있습니다.'),
        (('dry_mass','wet_mass'),'같은 야적장·하역량에서 건조기와 비가 잦은 기간의 기준 직접 PM10은 각각 몇 kg/년인가요? 같은 구간의 면적당 배출계수와 실제 노출면적으로도 계산할 수 있습니다.'),
        (('cover_share','cover_effect','dry_effect','wet_effect'),
         '덮개 대상의 기준 배출 비중과 덮개 저감률, 건조기·다우기 살수 저감률을 알려주세요.'),
        (('reduced_effect',),'살수 횟수를 줄인 뒤 다우기 저감률을 알려주세요. 비교 가능한 현장값이나 가정을 입력할 수 있습니다.'),
    ]
    resolved = set(fields)
    resolved.update(key for key,value in work['prices'].items() if value is not None)
    for season in ('dry','wet'):
        if work[season] is not None:
            resolved.add(season+'_mass')
    if not fields.get('runoff') or fields.get('water_amount')==0:
        resolved.update(('runoff_share','runoff_price'))
    if fields.get('runoff_share')==0:
        resolved.add('runoff_price')
    if fields.get('water_amount')==0:
        resolved.add('water_price')
    if work['reduced'] is None or work['wet_after']==0 and 'wet_target' in fields:
        resolved.add('reduced_effect')
    for keys,prompt in groups:
        remaining = tuple(key for key in keys if key not in resolved)
        if remaining:
            if len(keys)>1 and len(remaining)<len(keys):
                prompt = '아직 필요한 값은 '+', '.join(f'{SPECS[key][0]} ({SPECS[key][1]})' for key in remaining)+'입니다.'
            return remaining,prompt
    return (), ''
