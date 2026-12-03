"""Compare home retrofits at equal comfort and normalize observed heating use."""

from datetime import date, timedelta
from math import fsum, isfinite


KIND = 'home_retrofit'
ARMS = {'insulation':'단열만','boiler':'보일러만','joint':'동시 시공'}
FIELDS = {
    'place':('대상 지역',''), 'heat':('기준 유효 난방열','kWh'),
    'loss':('단열 후 난방부하 감소율','%'), 'old_eta':('기존 보일러 효율','%'),
    'new_eta':('교체 보일러 효율','%'), 'delta':('실내온도 상승','℃'),
    'balance':('난방 기준온도','℃'), 'cap':('세대당 시비 한도','원'), 'basis':('비교 기준',''),
    'fuel_tariff':('난방 연료 변동단가','원/kWh'),
    **{f'{key}_city':(f'{label} 세대당 실제 시비','원') for key,label in ARMS.items()},
    'season':('반동 평가기간',''), 'before':('공사 전 검침기간',''), 'after':('공사 후 검침기간',''),
    'before_empty':('공사 전 빈집 날짜',''), 'after_empty':('공사 후 빈집 날짜',''),
    'before_gas':('공사 전 거주일 난방 가스',''), 'after_gas':('공사 후 거주일 난방 가스',''),
    'before_hdd':('공사 전 거주일 난방도일','℃·일'), 'after_hdd':('공사 후 거주일 난방도일','℃·일'),
}
RANGES = {'heat':(0,10**8),'loss':(0,100),'old_eta':(1,100),'new_eta':(1,100),
          'delta':(0,10),'balance':(0,35),'before_gas':(0,10**8),'after_gas':(0,10**8),
          'before_hdd':(0,10**6),'after_hdd':(0,10**6),'fuel_tariff':(0,10**6)}


def validate(key,value):
    low,high=RANGES.get(key,(0,10**10))
    if type(value) not in (int,float) or not isfinite(value) or not low<=value<=high:
        raise ValueError(FIELDS[key][0]+'의 범위와 단위를 확인해 주세요.')


def dates(window):
    start,end=(date.fromisoformat(day) for day in window)
    if not 0 <= (end-start).days <= 731:
        raise ValueError('기간은 시작일과 종료일 순서로, 최대 732일 안에서 알려주세요.')
    return tuple((start+timedelta(days=offset)).isoformat() for offset in range((end-start).days+1))


def heating_degree_days(weather, window, base, vacancy=()):
    """Use occupied dates and a common daily base, withholding totals if coverage is incomplete."""
    period=dates(window)
    excluded=set(vacancy)
    if not excluded.issubset(period):
        raise ValueError('빈집 날짜가 해당 검침기간 안에 있어야 합니다.')
    occupied=[day for day in period if day not in excluded]
    if not occupied:
        raise ValueError('난방도일을 비교하려면 해당 검침기간에 거주일이 있어야 합니다.')
    available=[weather.get(day) for day in occupied]
    missing=sum(value is None for value in available)
    return dict(days=len(occupied), excluded=len(excluded), missing=missing,
                hdd=None if missing else fsum(max(0,base-t) for t in available))


def compare(fields,weather):
    """The envelope changes useful heat, and efficiency changes fuel per useful heat."""
    equal=fields.get('basis')=='equal_heat'
    keys=['place','basis','heat','old_eta','new_eta']
    if not equal:
        keys.insert(3,'loss')
    missing=[key for key in keys if key not in fields]
    rebound=None
    if 'delta' in fields and fields['delta']:
        for key in ('season','balance','weather'):
            if key not in fields:
                missing.append(key)
        if all(key in fields for key in ('season','balance','weather')):
            base=fields['balance']
            one=heating_degree_days(weather,fields['season'],base)
            two=heating_degree_days(weather,fields['season'],base+fields['delta'])
            rebound={'before':one,'after':two,'ratio':None}
            if one['hdd'] and two['hdd'] is not None:
                rebound['ratio']=two['hdd']/one['hdd']
    arms={}
    base_fuel=None
    if not any(key not in fields for key in keys):
        heat=fields['heat']
        eta0,eta1=fields['old_eta']/100,fields['new_eta']/100
        base_fuel=heat/eta0
        retained=1 if equal else 1-fields['loss']/100
        selection={'insulation':(heat*retained,eta0),'boiler':(heat,eta1)}
        if fields.get('combined'):
            selection['joint']=(heat*retained,eta1)
        for key,(useful,efficiency) in selection.items():
            fuel=useful/efficiency
            after=fuel*rebound['ratio'] if rebound and rebound['ratio'] is not None else None
            arms[key]=dict(useful=useful,eta=efficiency,fuel=fuel,saving=base_fuel-fuel,
                           warmer=after,less_saving=after-fuel if after is not None else None)
    cap=fields.get('cap')
    if cap is not None or fields.get('actual_city'):
        if cap is None:
            missing.append('cap')
        for key in ARMS if fields.get('combined') else ('insulation','boiler'):
            if f'{key}_city' not in fields:
                missing.append(f'{key}_city')
    tariff=fields.get('fuel_tariff')
    if fields.get('fuel_cost_requested') and tariff is None:
        missing.append('fuel_tariff')
    for key,arm in arms.items():
        paid=fields.get(f'{key}_city')
        arm['city_paid']=paid
        arm['eligible']=paid<=cap if paid is not None and cap is not None else None
        if tariff is not None:
            if not fields.get('delta') or arm['warmer'] is not None:
                adjusted_fuel=arm['warmer'] if arm['warmer'] is not None else arm['fuel']
                arm['fuel_cost_saving']=(base_fuel-adjusted_fuel)*tariff
    return dict(base_fuel=base_fuel,arms=arms,rebound=rebound,missing=missing)


def normalize(fields,weather):
    """Apply the baseline occupied-day heating gas per degree-day to the post weather."""
    missing=[key for key in ('place','before','after','before_empty','after_empty','before_gas','after_gas') if key not in fields]
    if 'before' in fields and 'after' in fields and fields['before'][1]>=fields['after'][0]:
        raise ValueError('공사 전 검침 종료일은 공사 후 검침 시작일보다 앞서야 합니다.')
    measure={}
    for side in ('before','after'):
        if side in fields:
            period=dates(fields[side])
            empty=fields.get(side+'_empty')
            if empty is not None:
                if not set(empty).issubset(period) or len(set(empty))==len(period):
                    raise ValueError(FIELDS[side+'_empty'][0]+'를 검침기간 내에서 다시 확인해 주세요.')
                if side+'_hdd' in fields:
                    measure[side]=dict(days=len(period)-len(set(empty)),excluded=len(set(empty)),missing=0,hdd=fields[side+'_hdd'])
                elif 'weather' in fields and 'balance' in fields:
                    measure[side]=heating_degree_days(weather,fields[side],fields['balance'],empty)
    manual=[key for key in ('before_hdd','after_hdd') if key in fields]
    if manual and len(manual)<2:
        missing.extend(key for key in ('before_hdd','after_hdd') if key not in fields)
    if not manual:
        missing.extend(key for key in ('weather','balance') if key not in fields)
    result=dict(missing=missing,weather=measure,adjustment=None)
    if not missing and all(side in measure and measure[side]['hdd'] is not None for side in ('before','after')):
        before,after=(measure[side]['hdd'] for side in ('before','after'))
        if before<=0 or after<=0:
            raise ValueError('날씨 보정을 하려면 냉방기가 아닌, 난방도일이 양수인 공사 전후 검침기간이 필요합니다.')
        raw=fields['before_gas']-fields['after_gas']
        expected=fields['before_gas']/before*after
        result['adjustment']=dict(raw=raw,expected=expected,saved=expected-fields['after_gas'])
    return result
