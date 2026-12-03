"""Operating-calendar, delivered heat and boiler outlet accounting."""

from math import isfinite


KIND = 'seasonal_heating'
INCHEON_TARIFF = 22.2879
GAS_HEAT = {'gross':42.7, 'net':38.5}
REGULATORY_NOX = 3.70
PERIODS = {'term':'학기', 'break':'방학', 'night':'추가 야간'}
FIELDS = {
    'place':('지역',''), 'units':('기존 보일러 전체','대'), 'replaced':('교체 보일러','대'),
    'share':('학기 신형 보일러 공급열 비중','%'), 'break_share':('방학 신형 보일러 공급열 비중','%'),
    'night_share':('야간 신형 보일러 공급열 비중','%'),
    'eta_old':('기존 보일러 열효율','%'), 'eta_new':('신형 보일러 열효율','%'),
    'new_output':('신형 보일러 1대 가용출력','kW'),
    'term_days':('학기 난방일','일'), 'break_days':('방학 난방일','일'),
    'term_daily':('학기 하루 난방시간','시간'), 'break_daily':('방학 하루 난방시간','시간'),
    'night_weekly':('야간 개방 주당 횟수','회'), 'night_weeks':('야간 개방 적용 주','주'),
    'night_per':('야간 1회 난방시간','시간'),
    'term_load':('학기 평균 난방부하','kW'), 'break_load':('방학 평균 난방부하','kW'),
    'night_load':('야간 평균 난방부하','kW'), 'ua':('유효 열손실률','kW/℃'),
    'term_indoor':('학기 실내 설정온도','℃'), 'term_outdoor':('학기 평균 외기온도','℃'),
    'break_indoor':('방학 실내 설정온도','℃'), 'break_outdoor':('방학 평균 외기온도','℃'),
    'night_indoor':('야간 실내 설정온도','℃'), 'night_outdoor':('야간 평균 외기온도','℃'),
    'heat_value':('같은 기준의 도시가스 발열량','MJ/Nm³'), 'gross_heat':('고지서와 같은 총발열량','MJ/Nm³'),
    'old_ef':('기존 보일러 출구 NOx 계수','g/Nm³'), 'new_ef':('신형 보일러 출구 NOx 계수','g/Nm³'),
    'price':('도시가스 사용량 요율','원/MJ'),
    'billed':('해당 기간 고지서 사용열량','MJ'), 'other':('같은 기간 비난방 연료열량','MJ'),
}
COUNTS = {'units','replaced','term_days','break_days','night_weekly','night_weeks'}


def checked(key, value):
    label,unit=FIELDS[key]
    lo,hi={'대':(0,1000),'%':(0,120),'kW':(0,1e7),'일':(0,366),'시간':(0,24),
           '회':(0,7),'주':(0,53),'kW/℃':(0,1e6),'℃':(-70,65),'MJ/Nm³':(1,150),
           'g/Nm³':(0,1000),'원/MJ':(0,1e5),'MJ':(0,1e13)}[unit]
    if key in ('share','break_share','night_share'):
        hi=100
    if key in ('eta_old','eta_new'):
        lo=1
    if key=='units':
        lo=1
    if type(value) not in (int,float) or not isfinite(value) or not lo<=value<=hi:
        raise ValueError(f'{label}의 값과 단위({unit})를 확인하세요.')
    if key in COUNTS and value!=int(value):
        raise ValueError(f'{label}을 정수로 알려주세요.')
    return int(value) if key in COUNTS else value


def load(fields, period):
    if f'{period}_load' in fields:
        return fields[f'{period}_load'], '현장 입력 평균 난방부하'
    if {'ua',f'{period}_indoor',f'{period}_outdoor'}<=fields.keys():
        return fields['ua']*max(fields[f'{period}_indoor']-fields[f'{period}_outdoor'],0), '열손실률 × 양의 실내외 온도차'
    return None,None


def hours(fields, period):
    keys=('night_weekly','night_weeks','night_per') if period=='night' else (f'{period}_days',f'{period}_daily')
    if not set(keys)<=fields.keys():
        return None,keys
    values=[fields[k] for k in keys]
    return (values[0]*values[1]*values[2] if len(values)==3 else values[0]*values[1]),keys


def fuel(fields, heat, share):
    if heat==0:
        return (0,0)
    old=3.6*heat*(1-share)/fields['eta_old']*100 if share<1 else 0
    new=3.6*heat*share/fields['eta_new']*100 if share>0 else 0
    return old,new


def assess(fields):
    f=dict(fields)
    for key in fields.keys() & (FIELDS.keys()-{'place'}):
        checked(key,fields[key])
    basis=f.get('basis')
    if basis is not None and basis not in GAS_HEAT:
        raise ValueError('열효율의 발열량은 총 또는 순 기준을 선택하세요.')
    if f.get('hv_ref') and basis:
        f.setdefault('heat_value',GAS_HEAT[basis])
        f.setdefault('gross_heat',GAS_HEAT['gross'])
    if f.get('regulatory_ref'):
        f.setdefault('old_ef',REGULATORY_NOX)
    if f.get('price_ref'):
        if f.get('region')!='28245':
            raise ValueError('이 요율 자료는 인천 계양구의 업무난방 계약을 비교할 때 선택하세요.')
        f.setdefault('price',INCHEON_TARIFF)
    if basis=='gross' and any(f.get(k,0)>100 for k in ('eta_old','eta_new')):
        raise ValueError('총발열량 기준의 열효율을 100% 이하로 확인해 주세요.')
    if f.get('replaced',0)>f.get('units',float('inf')):
        raise ValueError('교체 대수는 기존 전체 대수 이하여야 합니다.')
    if f.get('term_days',0)+f.get('break_days',0)>366:
        raise ValueError('겹치지 않는 학기·방학 난방일의 합계를 확인하세요.')
    shares={'term':'share','break':'break_share','night':'night_share'}
    if f.get('replaced')==0 and any(f.get(key,0)>0 for key in shares.values()):
        raise ValueError('교체 없이 신형이 담당할 난방열을 적용할 수 없습니다.')
    profiles={}
    common_ready=basis in GAS_HEAT and 'eta_old' in f
    for period in PERIODS:
        duration,keys=hours(f,period)
        kw,method=load(f,period)
        share=0 if f.get('replaced')==0 else f.get(shares[period])
        if duration is None or (duration and kw is None):
            continue
        if duration==0:
            kw,method=0,'가동 없음'
            share=0
        demand=duration*kw
        if demand and share is not None and share<100 and f.get('replaced') and f.get('units')==f['replaced']:
            raise ValueError(f'{PERIODS[period]}에 쓸 기존 보일러를 남기는 계획과 교체 대수를 확인하세요.')
        if duration and share and {'new_output','replaced'}<=f.keys() and kw*share/100>f['new_output']*f['replaced']+1e-9:
            raise ValueError(f'{PERIODS[period]} 신형 보일러 부하가 교체 설비의 가용출력을 넘습니다. 담당 비중이나 출력, 운전 조합을 확인하세요.')
        row=dict(hours=duration,hour_keys=keys,demand=demand,load=kw,load_method=method,share=share)
        if common_ready and share is not None and (not share or not demand or 'eta_new' in f):
            row['base']=fuel(f,demand,0)[0]
            row['old'],row['new']=fuel(f,demand,share/100)
        profiles[period]=row
    total_hours=sum(row['hours'] for row in profiles.values())
    if total_hours>8784:
        raise ValueError('기본 난방과 추가 야간 난방이 서로 겹치지 않는지 확인하세요.')
    billing_heat=None
    if {'billed','other'}<=f.keys():
        if f['other']>f['billed']:
            raise ValueError('비난방분이 고지서 사용열량보다 큽니다. 같은 계량기·기간인지 확인해 주세요.')
        billing_heat=f['billed']-f['other']
    required=list(PERIODS) if f.get('mode')=='extend' else ['term','break']
    totals=None
    if all('base' in profiles.get(key,{}) for key in required):
        regular=[profiles[k] for k in ('term','break')]
        night=profiles.get('night') if f.get('mode')=='extend' else None
        baseline=sum(r['base'] for r in regular)
        old=sum(r['old'] for r in regular)
        new=sum(r['new'] for r in regular)
        totals=dict(base=baseline,old=old,new=new,night_old=night['old'] if night else 0,night_new=night['new'] if night else 0)
        if 'heat_value' in f and 'old_ef' in f and ('new_ef' in f or not (totals['new']+totals['night_new'])):
            hv=f['heat_value']
            totals.update(nox_base=baseline/hv*f['old_ef']/1000,nox_old=old/hv*f['old_ef']/1000,
                          nox_new=new/hv*f.get('new_ef',0)/1000,
                          nox_night=(totals['night_old']*f['old_ef']+totals['night_new']*f.get('new_ef',0))/hv/1000)
        if 'price' in f and (basis=='gross' or {'heat_value','gross_heat'}<=f.keys()):
            factor=1 if basis=='gross' else f['gross_heat']/f['heat_value']
            totals['bill_multiplier']=factor*f['price']
    return dict(fields=f,profiles=profiles,totals=totals,billing_heat=billing_heat)
