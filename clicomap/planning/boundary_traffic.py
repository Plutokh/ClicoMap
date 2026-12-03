"""Compare a shared corridor's travel, emissions and enforcement spending."""

from math import fsum, isfinite

from clicomap.scenarios.emission_inventory import SPECIES as EMISSIONS


DIRECTIONS = {'forward': '정방향', 'reverse': '역방향'}
CASES = {'base':'미시행', 'a':'한 지역만 시행', 'both':'두 지역 공동 시행', 'b':'다른 지역만 시행', 'pause':'단속 중단 포함'}
LABELS = {
    'days':'평가 일수', 'species':'직접 배출 물질', 'pause_days':'중단 일수', 'pause_area':'단속을 중단하는 지역',
    'intent':'우선 확인 항목', 'direction_split':'양방향 구분', 'observation_date':'교통량 관측일',
    'detectors':'관측 검지기', 'flow':'대상 통행량', 'base_a':'기존 경로의 첫 지역 거리', 'base_b':'기존 경로의 둘째 지역 거리',
    'detour_a':'우회 경로의 첫 지역 거리', 'detour_b':'우회 경로의 둘째 지역 거리',
    'base_factor':'기존 경로 배출계수', 'detour_factor':'우회 경로 배출계수',
    'cancel':'통행 취소 비율', 'shift':'우회 비율', 'cost_a':'첫 지역 일 단속비', 'cost_b':'둘째 지역 일 단속비',
    'cost_shared':'공동 일 단속비', 'shared_paid_a':'공동비 중 첫 지역 부담',
}
ROUTE_FIELDS = ('flow','base_a','base_b','detour_a','detour_b','base_factor','detour_factor')


def label(key):
    if ':' not in key:
        return LABELS.get(key,key)
    direction, *rest = key.split(':')
    if direction in DIRECTIONS:
        if len(rest)==1:
            return DIRECTIONS[direction]+' '+LABELS[rest[0]]
        return DIRECTIONS[direction]+' '+CASES[rest[0]]+' '+LABELS[rest[1]]
    return LABELS.get(key,key)


def day_label(fields, case):
    if case in ('a','b'):
        return fields[case]['short']+'만 시행'
    return CASES[case]


def _number(value, upper, *, integer=False, lower=0):
    return type(value) in (int,float) and isfinite(value) and lower<=value<=upper and (not integer or value==int(value))


def update(previous, changes):
    fields={**previous, **changes}
    if 'species' in changes and previous.get('species') not in (None,changes['species']):
        fields={key:value for key,value in fields.items() if key in changes or not key.endswith('_factor')}
    if changes.get('clear_pause'):
        fields.pop('pause_days',None)
        fields.pop('pause_area',None)
    return {key:value for key,value in fields.items() if key!='clear_pause'}


def _validate(fields):
    for key,value in fields.items():
        leaf=key.rsplit(':',1)[-1]
        if leaf in ('days','pause_days') and not _number(value,366,integer=True,lower=1):
            raise ValueError('평가·중단 일수는 1일부터 366일 사이에서 확인해 주세요.')
        if leaf=='flow' and not _number(value,10**7,integer=True):
            raise ValueError(label(key)+'은 0 이상의 대/일로 알려주세요.')
        if leaf in ('cancel','shift') and not _number(value,100):
            raise ValueError(label(key)+'은 0~100%로 알려주세요.')
        if leaf in ROUTE_FIELDS and leaf!='flow' and not _number(value,10**5):
            raise ValueError(label(key)+' 값과 단위를 확인해 주세요.')
        if leaf in ('cost_a','cost_b','cost_shared','shared_paid_a') and not _number(value,10**11,integer=True):
            raise ValueError(label(key)+'은 0 이상의 원/일로 알려주세요.')
    if fields.get('species') not in (None,*EMISSIONS):
        raise ValueError('비교할 직접 배출 물질을 확인해 주세요.')
    if fields.get('pause_area') not in (None,'a','b'):
        raise ValueError('어느 지역의 단속을 멈추는지 확인해 주세요.')
    if 'days' in fields and fields.get('pause_days',0)>fields['days']:
        raise ValueError('단속을 쉬는 일수가 전체 평가 일수를 넘습니다.')
    if 'cost_shared' in fields and fields.get('shared_paid_a',0)>fields['cost_shared']:
        raise ValueError('한 지역의 공동비 부담분이 전체 공동비를 넘습니다.')
    for area in ('a','b'):
        if area in fields and not (fields[area]['code'].isdigit() and len(fields[area]['code'])==5 and fields[area]['short']):
            raise ValueError('비교 대상 지역을 확인해 주세요.')
    if 'a' in fields and 'b' in fields and fields['a']['code']==fields['b']['code']:
        raise ValueError('서로 다른 두 지역을 선택해 주세요.')
    for direction in DIRECTIONS:
        for case in ('a','b','both'):
            prefix=direction+':'+case+':'
            if fields.get(prefix+'shift',0)+fields.get(prefix+'cancel',0)>100+1e-12:
                raise ValueError(label(direction+':'+case+':shift')+'과 취소 비율의 합이 100%를 넘습니다.')
        for path in ('base','detour'):
            keys=[f'{direction}:{path}_{side}' for side in ('a','b')]
            if all(key in fields for key in keys) and sum(fields[key] for key in keys)<=0:
                raise ValueError(DIRECTIONS[direction]+'의 '+('기존' if path=='base' else '우회')+' 경로는 두 지역 합계가 0km를 넘어야 합니다.')


def _day(fields, case, direction):
    prefix=direction+':'
    route={key:fields[prefix+key] for key in ROUTE_FIELDS}
    volume=route['flow']
    if case=='base':
        cancel,shift=0.,0.
    else:
        cancel,shift=(fields[prefix+case+':'+key]/100 for key in ('cancel','shift'))
    canceled,rerouted=volume*cancel,volume*shift
    retained=max(0.,volume-canceled-rerouted)
    routes={}
    for area in ('a','b'):
        original=retained*route['base_'+area]*route['base_factor']/1000
        diverted=rerouted*route['detour_'+area]*route['detour_factor']/1000
        routes[area]=dict(base_kg=original,detour_kg=diverted,kg=fsum((original,diverted)),
                          detour_passages=rerouted if route['detour_'+area]>0 else 0.)
    return dict(retained=retained,canceled=canceled,rerouted=rerouted,areas=routes,
                kg=fsum(line['kg'] for line in routes.values()))


def _cost(fields, schedule):
    a_days=sum(days for case,days in schedule.items() if case in ('a','both'))
    b_days=sum(days for case,days in schedule.items() if case in ('b','both'))
    shared_days=schedule.get('both',0)
    shared=fields.get('cost_shared')
    first=fields.get('shared_paid_a')
    second=0 if shared==0 else None if first is None or shared is None else shared-first
    def amount(value, days):
        return 0 if not days else None if value is None else int(value)*days
    where={area:amount(fields.get('cost_'+area), days) for area, days in (('a',a_days),('b',b_days))}
    joint=amount(shared,shared_days)
    portions={'a':amount(first if shared!=0 else 0,shared_days), 'b':amount(second,shared_days)}
    totals={area:None if portions[area] is None or where[area] is None else portions[area]+where[area] for area in where}
    amounts=[*where.values(),joint]
    return dict(active_days={'a':a_days,'b':b_days,'joint':shared_days},direct=where,shared=joint,
                portions=portions,total_by_area=totals,total=None if None in amounts else sum(amounts))


def _summary(fields, daily, schedule, baseline):
    direction_plans={}
    for direction in DIRECTIONS:
        parts=[(daily[case][direction],days) for case,days in schedule.items() if days]
        direction_plans[direction]={
            key:fsum(part[key]*days for part,days in parts) for key in ('retained','canceled','rerouted','kg')}
        direction_plans[direction]['reduction']=baseline[direction]['kg']*fields['days']-direction_plans[direction]['kg']
        direction_plans[direction]['reroute_gain']=direction_plans[direction]['rerouted']-daily['both'][direction]['rerouted']*fields['days']
    areas={}
    for area in ('a','b'):
        amount=fsum(daily[case][direction]['areas'][area]['kg']*days
                    for case,days in schedule.items() if days for direction in DIRECTIONS)
        before=fsum(row['areas'][area]['kg']*fields['days'] for row in baseline.values())
        passages=fsum(daily[case][direction]['areas'][area]['detour_passages']*days
                      for case,days in schedule.items() if days for direction in DIRECTIONS)
        reference_passages=fsum(line['areas'][area]['detour_passages']*fields['days'] for line in daily['both'].values())
        areas[area]=dict(kg=amount,reduction=before-amount,detour_passages=passages,detour_gain=passages-reference_passages)
    return dict(schedule=schedule,directions=direction_plans,areas=areas,
                reduction=fsum(row['reduction'] for row in areas.values()),
                kg=fsum(row['kg'] for row in areas.values()),cost=_cost(fields,schedule))


def assess(fields):
    _validate(fields)
    questions=[]
    missing=[label(key) for key in ('days','species') if key not in fields]
    if 'a' not in fields or 'b' not in fields:
        questions.append('어느 두 시군구가 같은 통행로를 관리하나요?')
    if missing:
        questions.append('다음 조건을 알려주세요. '+', '.join(missing)+'. 예 · 평가 3일, 물질 NOx.')
    directions_missing={direction:[label(key) for key in ROUTE_FIELDS if direction+':'+key not in fields] for direction in DIRECTIONS}
    if any(directions_missing.values()):
        names=' · '.join(DIRECTIONS[d] for d,items in directions_missing.items() if items)
        questions.append(names+'의 대상 통행(대/일), 기존·우회 경로의 지역별 거리(km)와 배출계수(g/km)를 알려주세요.')
    regimes=('a','both')
    missing_regime=any(f'{d}:{case}:{key}' not in fields for d in DIRECTIONS for case in regimes for key in ('cancel','shift'))
    if missing_regime:
        questions.append('첫 지역 단독과 공동 시행에서 각 방향의 통행 취소·우회 비율을 각각 알려주세요.')
    work=dict(questions=questions,plans={},daily={},focus='both')
    if questions:
        return work
    horizon=int(fields['days'])
    day_cases=['base','a','both']
    has_b=all(f'{d}:b:{key}' in fields for d in DIRECTIONS for key in ('cancel','shift'))
    if has_b:
        day_cases.append('b')
    daily={case:{d:_day(fields,case,d) for d in DIRECTIONS} for case in day_cases}
    plans={case:_summary(fields,daily,{case:horizon},daily['base']) for case in day_cases}
    pausing=int(fields.get('pause_days',0))
    if pausing:
        off=fields.get('pause_area')
        if off is None:
            questions.append('어느 지역이 단속을 쉬나요? 중단하지 않는 지역은 그날 계속 시행합니다.')
        elif off=='a' and not has_b:
            questions.append(fields['b']['short']+' 단독 시행의 양방향 취소율과 우회율을 알려주세요.')
        else:
            other='b' if off=='a' else 'a'
            counts={'both':horizon-pausing,other:pausing}
            plans['pause']=_summary(fields,daily,counts,daily['base'])
    if fields.get('intent')=='cost' and any(plans[k]['cost']['total_by_area'][a] is None for k in ('a','both') for a in ('a','b')):
        questions.append('두 지역의 직접 단속비와 공동비(없으면 0원/일), 공동비가 있으면 첫 지역의 부담액을 알려주세요.')
    return dict(work,plans=plans,daily=daily,focus='pause' if 'pause' in plans else 'both')
