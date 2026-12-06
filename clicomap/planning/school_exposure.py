"""Compare school-front emission interventions and classroom ventilation on one clock."""

from math import isfinite

from .policy_workspace import _room


KIND = 'school_exposure'
ARMS = {
    'baseline': '기준', 'traffic': '차량 저감만', 'ventilation': '환기 개선만', 'combined': '공동 시행',
}
SCALARS = {
    'step': ('구간 길이', '시간', .016, 24),
    'volume': ('교실 체적', 'm³', 1, 1e6),
    'initial': ('초기 교실 PM2.5', 'µg/m³', 0, 1e5),
    'baseline_air': ('기존 외기교환율', '회/h', 0, 100),
    'open_air': ('개방 외기교환율', '회/h', 0, 100),
    'baseline_pen': ('기존 입자 통과율', '%', 0, 100),
    'open_pen': ('개방 입자 통과율', '%', 0, 100),
    'source': ('교실 내부 PM2.5 발생률', 'µg/h', 0, 1e10),
    'deposition': ('교실 입자 침착률', '회/h', 0, 100),
    'cadr': ('공통 유효 CADR', 'm³/h', 0, 1e6),
    'breath': ('학생 호흡률', 'm³/h', .01, 10),
    'threshold': ('창문 개방 기준 PM2.5', 'µg/m³', 0, 1e5),
    'clock_shift': ('교실 센서 시각 보정', '분', -1440, 1440),
}
SERIES = {
    'base_out': '기준 외기 PM2.5', 'policy_out': '차량 저감 후 외기 PM2.5', 'trigger': '판정용 외기 PM2.5',
    'obs_out': '외기 관측 PM2.5', 'obs_in': '교실 관측 PM2.5',
}
INTERVALS = {'vacation': '방학 구간', 'occupied': '재실 구간'}
PHYSICS = ('step','volume','initial','baseline_air','baseline_pen','open_air','open_pen','source','deposition','cadr')
ACTIVITY = {'안정':0, '걷기':1, '느린 달리기':2}
BREATH_SOURCE = 'https://doi.org/10.3390/ijerph17061988'
OBS_SOURCE = 'https://doi.org/10.5572/KOSAE.2021.37.5.744'
SCHOOL_STUDY = 'https://pmc.ncbi.nlm.nih.gov/articles/PMC11119005/'
# Yoon et al. Table 3 arithmetic means (m³/h), by sex and experimental activity.
BREATH_TABLE = {
    6: ((.46,.73,.81),(.42,.69,.77)), 7: ((.46,.75,.89),(.36,.61,.72)),
    8: ((.47,.80,.96),(.42,.74,.86)), 9: ((.49,.80,.97),(.44,.72,.87)),
    10: ((.47,.82,1.00),(.40,.73,.91)), 11: ((.48,.94,1.18),(.54,.87,1.03)),
    12: ((.57,1.07,1.33),(.50,.96,1.17)),
}


def checked(key, value):
    label, _, lower, upper = SCALARS[key]
    if type(value) not in (int,float) or not isfinite(value) or not lower <= value <= upper:
        raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    return value


def breathing(fields):
    ref = fields.get('breath_reference')
    if 'breath' in fields or not ref:
        return fields.get('breath'),None
    age,activity = ref['age'],ref['activity']
    if type(age) is not int or age not in BREATH_TABLE or activity not in ACTIVITY:
        raise ValueError('국내 호흡률 표 3은 만 6~12세의 안정·걷기·느린 달리기 중 선택해 주세요.')
    male,female = [group[ACTIVITY[activity]] for group in BREATH_TABLE[age]]
    return (male+female)/2,dict(age=age,activity=activity,male=male,female=female)


def aligned(fields):
    if not {'step','clock_shift','obs_out','obs_in'} <= fields.keys():
        return []
    shift = fields['clock_shift']/(60*fields['step'])
    if abs(shift-round(shift)) > 1e-8:
        raise ValueError('관측 평균 구간보다 세밀한 시각 차이입니다. 원시각에서 보정한 뒤 같은 구간으로 다시 평균해 주세요.')
    shift = round(shift)
    rows = [dict(hour=(i+shift)*fields['step'],outside=fields['obs_out'][i+shift],inside=value)
            for i,value in enumerate(fields['obs_in']) if 0 <= i+shift < len(fields['obs_out'])]
    if not rows:
        raise ValueError('시각을 보정하면 두 관측의 겹치는 구간이 없습니다. 같은 날짜의 시작과 보정 방향을 확인해 주세요.')
    return rows


def path(fields, outside, openings, attendance, breath, *, improved):
    dt = fields['step']
    state = dict(initial=fields['initial'],outdoor=0.,intern=0.)
    integral = dose = 0.
    rows = []
    for i,level in enumerate(outside):
        opens = improved and openings[i]
        air = fields['open_air'] if opens else fields['baseline_air']
        pen = (fields['open_pen'] if opens else fields['baseline_pen'])/100
        forcing = dict(initial=0.,outdoor=pen*air*level,intern=fields['source']/fields['volume'])
        loss = air+fields['deposition']+fields['cadr']/fields['volume']
        start = sum(state.values())
        parts = {key:_room(state[key],forcing[key],loss,dt) for key in state}
        state = {key:value['end'] for key,value in parts.items()}
        mean = sum(row['mean'] for row in parts.values())
        occupied = attendance[i]
        if occupied:
            integral += mean*dt
            if breath is not None:
                dose += mean*dt*breath
        rows.append(dict(interval=i+1,start=start,end=sum(state.values()),mean=mean,air=air,penetration=pen,
                         forcing=forcing,loss=loss,outside=level,open=opens,occupied=occupied,
                         outside_mean=parts['outdoor']['mean']))
    hours = dt*sum(attendance)
    return dict(rows=rows,integral=integral,hours=hours,mean=integral/hours if hours else None,
                dose=dose if breath is not None else None)


def assess(fields):
    for key in fields.keys() & SCALARS.keys():
        checked(key,fields[key])
    for key in fields.keys() & (SERIES.keys() | INTERVALS.keys()):
        values=fields[key]
        if not isinstance(values,list) or not 1<=len(values)<=96:
            raise ValueError('한 번에 1~96개 구간을 같은 간격으로 입력해 주세요.')
        if key in INTERVALS and (any(type(v) is not int or not 1<=v<=96 for v in values) or len(set(values))!=len(values)):
            raise ValueError('재실·방학 구간을 중복 없이 1부터 번호로 표시해 주세요.')
        if key in SERIES and any(type(v) not in (int,float) or not isfinite(v) or not 0<=v<=1e5 for v in values):
            raise ValueError(f'{SERIES[key]}의 농도와 단위를 확인해 주세요.')
    count = len(fields.get('base_out',[]))
    for key in ('policy_out','trigger'):
        if count and key in fields and len(fields[key])!=count:
            raise ValueError(f'{SERIES[key]} 구간 수를 기준 외기와 맞춰 주세요.')
    for key in ('vacation','occupied'):
        if count and key in fields and max(fields[key])>count:
            raise ValueError(f'{INTERVALS[key]} 번호가 입력 외기 농도 구간을 벗어났습니다.')
    if set(fields.get('occupied',())) & set(fields.get('vacation',())):
        raise ValueError('같은 구간이 재실과 방학 양쪽에 들어갔습니다. 구간 번호를 확인해 주세요.')
    observations = aligned(fields)
    breath,reference = breathing(fields)
    work = dict(paths={},aligned=observations,breath=breath,reference=reference)
    ready = {*PHYSICS,'base_out','policy_out'}
    if fields.get('rule'):
        ready |= {'threshold','trigger'}
    if not ready <= fields.keys():
        return work
    if fields.get('exclude_vacation') and not (fields.keys() & INTERVALS.keys()):
        return work
    occupied = set(fields.get('occupied',range(1,count+1)))-set(fields.get('vacation',()))
    attendance = [i in occupied for i in range(1,count+1)]
    if not fields.get('rule'):
        openings = [True]*count
    else:
        cut = fields['threshold']
        inclusive = fields.get('inclusive',False)
        openings = [v<cut or inclusive and v==cut for v in fields['trigger']]
    for arm in ARMS:
        outdoor = fields['policy_out'] if arm in ('traffic','combined') else fields['base_out']
        work['paths'][arm] = path(fields,outdoor,openings,attendance,breath,improved=arm in ('ventilation','combined'))
    work['open_count'] = sum(openings)
    return work
