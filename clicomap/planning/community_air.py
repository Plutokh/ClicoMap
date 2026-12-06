"""Compare purifier and window operation for one occupied room."""

from math import isfinite

from .policy_workspace import _room


KIND = 'community_air'
EVENTS = {'clean':'청소', 'cook':'조리'}
FIELDS = {
    'place':('대상 지역',''), 'volume':('실내 체적','m³'), 'hours':('하루 이용 시간','시간'),
    'initial':('초기 실내 PM2.5','µg/m³'), 'outside':('외기 PM2.5','µg/m³'),
    'source':('평상시 실내 PM2.5 발생률','µg/h'), 'deposition':('실내 PM2.5 침착률','회/h'),
    'air_a':('A안 외기교환율','회/h'), 'air_b':('B안 외기교환율','회/h'),
    'pen_a':('A안 외기입자 통과율','%'), 'pen_b':('B안 외기입자 통과율','%'),
    'cadr_a':('A안 유효 CADR','m³/h'), 'cadr_b':('B안 유효 CADR','m³/h'),
    'watts_a':('A안 소비전력','W'), 'watts_b':('B안 소비전력','W'), 'tariff':('전력량 요율','원/kWh'),
    'aged':('지연 필터 유효 CADR','m³/h'), 'delay_months':('교체 지연','개월'),
    'days':('같은 조건으로 계산할 이용일','일'), 'threshold':('고농도 판정 기준','µg/m³'),
    'filter_price':('필터 1회 교체비','원'), 'filter_count':('평가 기간 필터 교체 횟수','회'),
}
for key, label in EVENTS.items():
    FIELDS.update({f'{key}_start':(f'{label} 시작까지','시간'),
                   f'{key}_hours':(f'{label} 지속시간','시간'),
                   f'{key}_extra':(f'{label} 추가 PM2.5 발생률','µg/h')})
COUNTS = {'delay_months','days','filter_count'}
ROOM = {'volume','hours','initial','outside','source','deposition','air_a','pen_a','cadr_a'}


def checked(key, value):
    label,unit=FIELDS[key]
    limits={'m³':(1,1e7),'시간':(0,24),'µg/m³':(0,1e6),'µg/h':(0,1e12),'회/h':(0,100),
            '%':(0,100),'m³/h':(0,1e7),'W':(0,1e7),'원/kWh':(0,1e6),
            '개월':(0,36),'일':(1,1096),'원':(0,1e12),'회':(0,200)}
    lo,hi=limits[unit]
    if key in {'hours','clean_hours','cook_hours'}:
        lo=.001
    if type(value) not in (int,float) or not isfinite(value) or not lo<=value<=hi:
        raise ValueError(f'{label}의 값과 단위({unit})를 확인하세요.')
    if key in COUNTS and value!=int(value):
        raise ValueError(f'{label} 값을 정수로 알려주세요.')
    return int(value) if key in COUNTS else value


def event_windows(fields):
    hours=fields.get('hours')
    bounds={0,hours} if hours is not None else {0}
    incomplete=[]
    events=[]
    for event in EVENTS:
        keys=[f'{event}_{part}' for part in ('start','hours','extra')]
        if not any(key in fields for key in keys):
            continue
        if missing:=[key for key in keys if key not in fields]:
            incomplete.extend(missing)
            continue
        start,span,extra=(fields[key] for key in keys)
        if hours is not None and start+span>hours+1e-9:
            raise ValueError(f'{EVENTS[event]} 구간은 이용 시간 안에 있어야 합니다.')
        bounds.update((start,min(start+span,hours) if hours is not None else start+span))
        events.append((event,start,start+span,extra))
    marks=sorted(bounds)
    windows=[(start,end-start,tuple((key,extra) for key,a,b,extra in events if a<=start<b))
             for start,end in zip(marks,marks[1:]) if end-start>1e-10]
    return windows,incomplete


def above(start, end, force, loss, hours, threshold):
    """One analytic monotone interval. Find the crossing without sampling it."""
    if min(start,end)>threshold:
        return hours
    if max(start,end)<=threshold:
        return 0.
    rising=end>start
    lo,hi=0.,hours
    for _ in range(48):
        middle=(lo+hi)/2
        level=_room(start,force,loss,middle)['end']
        if (level>threshold)==rising:
            hi=middle
        else:
            lo=middle
    crossing=(lo+hi)/2
    return hours-crossing if rising else crossing


def path(fields, windows, air, penetration, cadr):
    volume=fields['volume']
    current={'시작 농도':fields['initial'],'외기 유입':0.,'평소 실내 발생':0.,'청소':0.,'조리':0.}
    exposure=dict.fromkeys(current,0.)
    rows=[]
    curve=[dict(time=0.,value=sum(current.values()))]
    high=0.
    for clock,span,events in windows:
        loss=air+fields['deposition']+cadr/volume
        rates={'시작 농도':0.,'외기 유입':air*penetration*fields['outside'],
               '평소 실내 발생':fields['source']/volume,'청소':0.,'조리':0.}
        for key,extra in events:
            rates[EVENTS[key]]=extra/volume
        start=sum(current.values())
        total_force=sum(rates.values())
        for name,rate in rates.items():
            result=_room(current[name],rate,loss,span)
            current[name]=result['end']
            exposure[name]+=result['mean']*span
        end=sum(current.values())
        high_in_window=None
        if 'threshold' in fields:
            high_in_window=above(start,end,total_force,loss,span,fields['threshold'])
            high+=high_in_window
        for i in range(1,13):
            t=i*span/12
            curve.append(dict(time=clock+t,value=_room(start,total_force,loss,t)['end']))
        rows.append(dict(start=clock,hours=span,initial=start,end=end,force=total_force,loss=loss,high=high_in_window,
                         outside_force=rates['외기 유입'],source_force=sum(rates[k] for k in ('평소 실내 발생','청소','조리')),
                         active=[EVENTS[key] for key,_ in events]))
    integral=sum(exposure.values())
    return dict(integral=integral,mean=integral/fields['hours'],contribution=exposure,
                high=high if 'threshold' in fields else None,rows=rows,curve=curve,air=air,penetration=penetration,cadr=cadr)


def assess(fields, reference=None):
    f=dict(fields)
    for key in FIELDS.keys() & f.keys()-{'place'}:
        checked(key,f[key])
    mode=f.get('mode','compare')
    if f.get('same_cadr') and 'cadr_a' in f:
        f.setdefault('cadr_b',f['cadr_a'])
    for arm in ('a','b'):
        if f.get('watts_'+arm)==0 and f.get('cadr_'+arm,0)>0:
            raise ValueError(f'{arm.upper()}안 유효 CADR이 양수이면 그 운전단의 소비전력을 확인하세요.')
    if f.get('same_window'):
        for key in ('air','pen'):
            if key+'_a' in f:
                f.setdefault(key+'_b',f[key+'_a'])
    windows,missing=event_windows(f)
    arms={}
    if ROOM<=f.keys() and windows and not missing:
        if mode=='delay':
            window='b' if {'air_b','pen_b'}<=f.keys() else 'a'
            air=f['air_'+window]
            penetration=f['pen_'+window]/100
            arms['a']=path(f,windows,air,penetration,f['cadr_a'])
            if 'aged' in f:
                arms['b']=path(f,windows,air,penetration,f['aged'])
        else:
            for arm in ('a','b'):
                if {key+'_'+arm for key in ('air','pen','cadr')}<=f.keys():
                    arms[arm]=path(f,windows,f['air_'+arm],f['pen_'+arm]/100,f['cadr_'+arm])
    energy={}
    if mode!='delay':
        for arm in ('a','b'):
            cadr,watt=f.get('cadr_'+arm),f.get('watts_'+arm)
            if watt is None:
                continue
            energy[arm]=dict(efficiency=None if cadr is None or watt==0 else 1000*cadr/watt,
                             kwh=None if 'hours' not in f else watt*f['hours']/1000)
    cost=(f['filter_price']*f['filter_count'] if {'filter_price','filter_count'}<=f.keys() else
          reference['annual'] if reference and 'filter_price' not in f and 'filter_count' not in f else None)
    return dict(fields=f,arms=arms,energy=energy,filter_cost=cost,missing=missing,windows=windows)
