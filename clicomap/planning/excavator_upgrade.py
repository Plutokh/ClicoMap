"""Compare non-road excavator retrofit, fuel and usage scenarios."""

from math import isfinite

from .forklift_priority import CAPSS_LOAD


CAPSS = dict(title='CAPSS 산정편람 Ⅶ · 건설장비 표 8-35~8-39',
             url='https://capss.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49')
GRANTS = dict(title='경기도청 · 5톤급 굴착기 엔진교체 지원단가 참고',
              url='https://www.gg.go.kr/contents/contents.do?ciIdx=884&menuId=2559')
COUNCIL = dict(title='화성시의회 · 2025 행정사무감사 건설기계 엔진교체 목표',
               url='https://council.hscity.go.kr/cnts/mnt/mntsViewer.php?mode=spkr1&schSn=7453&spkrCd=MBR9070')
INSPECTION = dict(title='화성특례시 · 건설기계 정기검사 안내',
                  url='https://www.hscity.go.kr/www/partInfo/trnsportEnvrn/carInfo/carInfo03/carInfo0302.jsp')
PEMS = dict(title='국립환경과학원 · 건설기계 실제 작업조건별 배출특성 연구',
            url='https://dl.nanet.go.kr/detail/MONO12024000010217')
HVO_TRIAL = dict(title='영국 HS2 · 20톤급 굴착기 두 종 HVO 현장 시험',
                 url='https://learninglegacy.hs2.org.uk/document/alternative-fuels-and-additives-in-construction/')

TIERS = ('Tier-1','Tier-2','Tier-3','Tier-4')
SPECIES = ('PM10','PM2.5','TSP','NOx','SOx','VOC','CO','NH3')
GRANT_CHOICES = {'tier3':('5톤급 Tier-3 장치 지원 참고값 적용',13_282_000),
                 'ed22':('5톤급 Tier-4 ED22 장치 지원 참고값 적용',14_397_000),
                 'd24nap':('5톤급 Tier-4 D24NAP 장치 지원 참고값 적용',17_839_000)}
CAPSS_CHOICE = '확인한 엔진 규제 단계에 CAPSS 굴착기 배출계수 적용'
LOAD_CHOICE = '두 엔진에 CAPSS 건설장비 대표 부하율 48% 적용'
MATCHED_CHOICE = '같은 작업 범위에서 측정한 연간 배기관 질량으로 비교'
PRICE_ONLY = '같은 경유와 작업량을 유지하고 유류비만 보조'
SPECS = {
    'fleet':('비교 대상 굴착기','대',100_000),
    'hours':('공통 대당 연간 가동시간','시간',8_784),
    'spring_hours':('봄철 대당 가동시간','시간',2_208),
    'other_hours':('봄철 이외 대당 가동시간','시간',8_784),
    'old_rated':('기존 엔진 정격출력','kW',2_000), 'new_rated':('교체 엔진 정격출력','kW',2_000),
    'old_average':('기존 엔진 실측 평균 축출력','kW',2_000), 'new_average':('교체 엔진 실측 평균 축출력','kW',2_000),
    'old_load':('기존 엔진 평균 부하율','%',100), 'new_load':('교체 엔진 평균 부하율','%',100),
    'old_coefficient':('기존 엔진 배출계수','g/kWh',100_000), 'new_coefficient':('교체 엔진 배출계수','g/kWh',100_000),
    'old_warranty':('기존 엔진 보증기간 초과','년',100), 'new_warranty':('교체 엔진 보증기간 초과','년',100),
    'old_sulfur':('기존 연료 황함량','%',100), 'new_sulfur':('교체 엔진 연료 황함량','%',100),
    'fuel_before':('연료안 기존 연간 연료량','L',10**10), 'fuel_after':('연료안 변경 후 연간 연료량','L',10**10),
    'fuel_old_factor':('기존 연료 배출계수','g/L',100_000), 'fuel_new_factor':('대체 연료 배출계수','g/L',100_000),
    'days_before':('기존 주당 작업일','일',7), 'days_after':('변경 후 주당 작업일','일',7),
    'weeks':('연간 작업 주수','주',53), 'investment':('대당 순초기비','원',10**10),
    'saving':('대당 작업일당 연료비 절감','원/일',10**9), 'fixed':('대당 연간 추가 고정비','원/년',10**10),
    'measured_old':('기존 연간 배기관 실측 질량','kg',10**8), 'measured_new':('교체 후 연간 배기관 실측 질량','kg',10**8),
}

# Each row is the lower/upper rated kW bound, SOx multiplier, NOx, VOC, CO and PM10.
FACTORS = {
    'Tier-1': ((19,37,5.38,9.70,1.23,4.10,.48),(37,75,5.30,9.70,1.23,4.10,.36),
               (75,130,5.20,9.70,1.23,3.73,.36),(130,560,5.08,9.70,1.23,3.73,.32)),
    'Tier-2': ((19,37,5.38,5.31,.50,3.11,.57),(37,75,5.30,5.31,.50,2.83,.38),
               (75,130,5.20,4.68,.44,2.83,.28),(130,560,5.08,4.11,.25,1.41,.14)),
    'Tier-3': ((19,37,5.38,5.23,.59,2.81,.28),(37,75,5.30,3.35,.25,2.56,.28),
               (75,130,5.20,3.54,.13,1.50,.19),(130,560,5.08,3.55,.18,1.78,.16)),
    'Tier-4': ((0,8,5.420,5.230,.233,1.931,.206),(8,19,5.420,5.370,.419,1.790,.185),
               (19,37,5.380,3.374,.059,.195,.006),(37,56,5.300,3.501,.078,.391,.011),
               (56,130,5.200,.188,.017,.071,.016),(130,560,5.080,.191,.023,.106,.010)),
}
PM = ('PM10','PM2.5','TSP')


def _validate(fields):
    for key,(label,unit,limit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (type(value) not in (float,int) or not isfinite(value) or not 0 <= value <= limit
                or unit in ('대','일','원','원/일','원/년') and int(value)!=value
                or key in ('old_rated','new_rated','fleet') and value==0):
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    for arm in ('old','new'):
        if fields.get(arm+'_average',0)>fields.get(arm+'_rated',float('inf')):
            raise ValueError('같은 엔진의 평균 축출력은 정격출력을 넘을 수 없습니다.')
    if fields.get('species') not in (None,*SPECIES):
        raise ValueError('배출 물질을 확인해 주세요.')
    if any(fields.get(key) not in (None,*TIERS) for key in ('old_tier','new_tier')):
        raise ValueError('등록 또는 교체 서류에서 엔진 규제 단계를 확인해 주세요.')
    if fields.get('grant') not in (None,*GRANT_CHOICES):
        raise ValueError('공개 지원 단가의 규격을 확인해 주세요.')
    if (key:=fields.get('grant')) and fields.get('new_tier') not in (None,'Tier-3' if key=='tier3' else 'Tier-4'):
        raise ValueError('공개 지원 단가 규격과 입력한 교체 엔진 규제 단계가 서로 다릅니다.')


def _hours(fields):
    annual = fields.get('hours')
    spring,other = (fields.get(key) for key in ('spring_hours','other_hours'))
    if spring is not None and other is not None:
        total = spring+other
        if total>8_784 or annual is not None and abs(annual-total)>1e-8:
            raise ValueError('연간 가동시간을 봄철과 나머지 구간이 겹치지 않는 합계로 알려주세요.')
        return total
    if annual is not None and (spring or other or 0)>annual:
        raise ValueError('같은 장비의 일부 기간 가동시간은 연간 합계 이하여야 합니다.')
    return annual


def _coefficient(fields, arm, rated):
    species,tier = fields.get('species'),fields.get(arm+'_tier')
    if species is None:
        return None,None
    if arm+'_coefficient' in fields:
        return fields[arm+'_coefficient'],None
    if not fields.get('capss') or rated is None or tier is None:
        return None,None
    row = next((row for row in FACTORS[tier] if row[0]<=rated<row[1]),None)
    if row is None:
        return None,None
    low,high,sx,no,voc,co,pm = row
    base = {'SOx':sx,'NOx':no,'VOC':voc,'CO':co,'PM10':pm,'PM2.5':pm*.92,'TSP':pm,'NH3':.002}[species]
    base = round(base,9)
    years = fields.get(arm+'_warranty')
    annual = .03 if species in PM else .015 if species in ('VOC','CO') else 0
    multiplier = 1
    if species=='SOx':
        multiplier = fields.get(arm+'_sulfur')
    elif annual:
        multiplier = 1+annual*min(years,20) if years is not None else None
    applied = round(base*multiplier,9) if multiplier is not None else None
    return applied,dict(low=low,high=high,tier=tier,base=base,multiplier=multiplier,annual=annual)


def _engine(fields, arm, hours):
    rated,measured,load = (fields.get(arm+key) for key in ('_rated','_average','_load'))
    load_reference = rated is not None and load is None and measured is None and bool(fields.get('capss_load'))
    if load_reference:
        load = CAPSS_LOAD
    power = measured if measured is not None else rated*load/100 if rated is not None and load is not None else None
    fleet = fields.get('fleet')
    energy = power*hours*fleet if None not in (power,hours,fleet) else None
    coefficient,reference = _coefficient(fields,arm,rated)
    mass = energy*coefficient/1000 if None not in (energy,coefficient) else None
    return dict(power=power,load=load,load_reference=load_reference,energy=energy,coefficient=coefficient,reference=reference,mass=mass)


def _payback(fields):
    weeks,saving,fixed,investment = (fields.get(key) for key in ('weeks','saving','fixed','investment'))
    sides = {}
    for side in ('before','after'):
        days = fields.get('days_'+side)
        annual_days = days*weeks if days is not None and weeks is not None else None
        if annual_days is not None and annual_days>366:
            raise ValueError('연간 작업일이 366일을 넘습니다. 주당 작업일과 연간 작업 주수를 확인해 주세요.')
        net = annual_days*saving-fixed if None not in (annual_days,saving,fixed) else None
        period = None
        if investment is not None and net is not None:
            if investment==0:
                period = 0
            elif net>0:
                period = investment/net
        sides[side] = dict(days=annual_days,net=net,period=period)
    return sides


def assess(fields):
    _validate(fields)
    hours = _hours(fields)
    old,new = (_engine(fields,arm,hours) for arm in ('old','new'))
    engine_saved = old['mass']-new['mass'] if None not in (old['mass'],new['mass']) else None
    fuel = {}
    for key,activity,factor in (('old','fuel_before','fuel_old_factor'),('new','fuel_after','fuel_new_factor')):
        fuel[key] = fields[activity]*fields[factor]/1000 if fields.get('species') and fields.get('fuel_name') and {activity,factor}<=fields.keys() else None
    fuel_saved = 0 if fields.get('price_only') else fuel['old']-fuel['new'] if None not in (fuel['old'],fuel['new']) else None
    rate = GRANT_CHOICES[fields['grant']][1] if fields.get('grant') else None
    grant = rate*fields['fleet'] if rate is not None and 'fleet' in fields else None
    observed = fields['measured_old']-fields['measured_new'] if fields.get('matched') and fields.get('species') and {'measured_old','measured_new'}<=fields.keys() else None
    return dict(hours=hours,old=old,new=new,engine_saved=engine_saved,fuel=fuel,fuel_saved=fuel_saved,
                payback=_payback(fields),grant_rate=rate,grant=grant,observed=observed)
