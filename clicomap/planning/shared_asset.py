"""Attribute shared fleet spending, work and travel emissions to distinct places."""

from math import fsum, isfinite


AREAS = ('a', 'b', 'outside')
OPTIONS = {'current': '현재 차고지', 'alternative': '차고지 이전안'}
LABELS = {
    'area_a': '첫 참여 도시', 'area_b': '둘째 참여 도시',
    'days': '운영 일수', 'asset': '장비 유형', 'share_a': '첫 도시 공동비 부담률',
    'common': '장비 공동비', 'direct_a': '첫 도시 직접비', 'direct_b': '둘째 도시 직접비',
    'travel_mode': '이동비 적용 방식', 'travel_rate': '공차 이동 단가', 'travel_payer': '공차 이동비 부담 주체',
    'work_a': '첫 도시 청소거리', 'work_b': '둘째 도시 청소거리',
    'avoided_a': '첫 도시 청소거리당 재비산 PM10 회피', 'avoided_b': '둘째 도시 청소거리당 재비산 PM10 회피',
    'work_factor': '작업차 주행 PM10 배출계수', 'travel_factor': '공차 이동 PM10 배출계수',
    'depot': '차고지 소재 도시', 'travel_a': '첫 도시 공차 왕복', 'travel_b': '둘째 도시 공차 왕복',
    'travel_outside': '관할 밖 공차 왕복', 'intent': '우선 확인 항목',
}


def label(key):
    option, sep, field = key.partition(':')
    return (OPTIONS[option] + ' ' + LABELS[field]) if sep and option in OPTIONS else LABELS.get(key,key)


def update(previous, changes):
    fields={**previous, **changes}
    if changes.get('travel_mode')=='included':
        for key in ('travel_rate','travel_payer'):
            if key not in changes:
                fields.pop(key,None)
    return fields


def _validate(fields):
    for key,value in fields.items():
        name=key.rsplit(':',1)[-1]
        limits={
            'days':(366,True), 'share_a':(100,False),
            'common':(1e11,True), 'direct_a':(1e11,True), 'direct_b':(1e11,True),
            'travel_rate':(1e7,False), 'work_a':(1e5,False), 'work_b':(1e5,False),
            'avoided_a':(1e4,False), 'avoided_b':(1e4,False), 'work_factor':(1e4,False), 'travel_factor':(1e4,False),
            'travel_a':(1e5,False), 'travel_b':(1e5,False), 'travel_outside':(1e5,False),
        }
        if name in limits:
            upper,integer=limits[name]
            if type(value) not in (int,float) or not isfinite(value) or not (1 if name=='days' else 0)<=value<=upper or integer and value!=int(value):
                raise ValueError(label(key)+'의 범위와 단위를 확인해 주세요.')
        if name=='depot' and value not in ('a','b'):
            raise ValueError('차고지 소재 도시를 확인해 주세요.')
    if fields.get('travel_mode') not in (None,'included','incremental'):
        raise ValueError('공차 이동비의 비용 항목을 확인해 주세요.')
    if fields.get('travel_payer') not in (None,'a','b','shared','depot'):
        raise ValueError('공차 이동비를 부담하는 주체를 확인해 주세요.')
    if fields.get('travel_mode')=='included' and ('travel_rate' in fields or 'travel_payer' in fields):
        raise ValueError('공차 이동비를 기존 비용에 포함할지, 거리 단가로 추가할지 하나만 선택해 주세요.')
    if all(key in fields for key in ('area_a','area_b')) and fields['area_a']['code']==fields['area_b']['code']:
        raise ValueError('공동사업에 참여하는 서로 다른 두 도시를 알려주세요.')


def _complete(value):
    return None if any(item is None for item in value) else fsum(value)


def _cost(fields, option, travel):
    days=fields.get('days')
    shared=fields.get('common')
    share=fields.get('share_a')
    mode=fields.get('travel_mode')
    rate=fields.get('travel_rate')
    payer=fields.get('travel_payer')
    if payer=='depot':
        payer=fields.get(option+':depot')
    driving=0. if mode=='included' else _complete(travel.values())*rate if mode=='incremental' and rate is not None and all(v is not None for v in travel.values()) else None
    direct={k:fields.get('direct_'+k) for k in ('a','b')}
    base_total=_complete([shared,*direct.values()])
    total=_complete([base_total,driving])
    shared_pool=shared
    if payer=='shared':
        shared_pool=_complete([shared,driving])
    by_city={}
    common_by_city,base_by_city={},{}
    for k in ('a','b'):
        part=None if share is None or shared_pool is None else shared_pool*(share if k=='a' else 100-share)/100
        if shared_pool==0:
            part=0.
        common_by_city[k]=None if part is None or days is None else part*days
        split=None if share is None or shared is None else shared*(share if k=='a' else 100-share)/100
        base=_complete([direct[k],0. if shared==0 else split])
        base_by_city[k]=None if base is None or days is None else base*days
        burden=_complete([direct[k],part])
        if mode=='incremental':
            if payer==k:
                burden=_complete([burden,driving])
            elif payer is None and driving!=0:
                burden=None
        elif mode is None:
            burden=None
        by_city[k]=None if burden is None or days is None else burden*days
    return dict(total=None if total is None or days is None else total*days,
                local_base=None if base_total is None or days is None else base_total*days,
                direct={k:None if value is None or days is None else value*days for k,value in direct.items()},
                shared=None if shared is None or days is None else shared*days,shared_by_city=common_by_city,
                travel=None if driving is None or days is None else driving*days,payer=payer,by_city=by_city,base_by_city=base_by_city)


def _case(fields,option):
    travel={k:fields.get(option+':travel_'+k) for k in AREAS}
    days=fields.get('days')
    applicable=fields.get('asset')=='cleaner'
    work_factor=fields.get('work_factor')
    travel_factor=fields.get('travel_factor')
    ledger={}
    for area in AREAS:
        work=(0. if area=='outside' else fields.get('work_'+area)) if applicable else None
        rate=0. if area=='outside' else fields.get('avoided_'+area)
        def mass(km,factor,scale=1):
            if not applicable or days is None or km is None:
                return None
            if km==0:
                return 0.
            return None if factor is None else days*km*factor/scale
        avoided=mass(work,rate)
        tail=mass(work,work_factor,1000)
        deadhead=mass(travel[area],travel_factor,1000)
        complete=_complete([avoided,tail,deadhead])
        ledger[area]=dict(work_km=work,travel_km=travel[area],avoided=avoided,work_emissions=tail,
                          travel_emissions=deadhead,net=None if complete is None else avoided-tail-deadhead)
    return dict(depot=fields.get(option+':depot'),travel_km_total=_complete(travel.values()),area=ledger,
                net=_complete([row['net'] for row in ledger.values()]),
                participating_net=_complete([ledger[k]['net'] for k in ('a','b')]),
                travel_emissions=_complete([row['travel_emissions'] for row in ledger.values()]),cost=_cost(fields,option,travel))


def assess(fields):
    _validate(fields)
    if 'area_a' not in fields or 'area_b' not in fields:
        return dict(cases={},focus='current',questions=['어느 두 시군구가 장비를 함께 운영하나요?'])
    cases={'current':_case(fields,'current')}
    if any(key.startswith('alternative:') for key in fields) or fields.get('intent')=='depot':
        cases['alternative']=_case(fields,'alternative')
    alternative=cases.get('alternative',{})
    focus='alternative' if any(alternative.get(key) is not None for key in ('net','travel_km_total')) or alternative.get('cost',{}).get('total') is not None else 'current'
    questions=[]
    if 'days' not in fields:
        questions.append('비교할 운영 일수를 알려주세요. 예 · 운영 10일.')
    if fields.get('intent')=='source':
        return dict(cases=cases,focus=focus,questions=[])
    interested=fields.get('intent','cost')
    if interested in ('cost','both'):
        missing=[label(key) for key in ('common','direct_a','direct_b') if key not in fields]
        if missing:
            questions.append('하루 비용을 각각 알려주세요. '+', '.join(missing)+' (원/일).')
        if fields.get('common',None)!=0 and 'share_a' not in fields:
            questions.append('공동비의 도시별 분담률을 알려주세요. 예 · 참여 도시가 절반씩 부담합니다.')
    if fields.get('travel_mode') is None and (interested in ('cost','both') or any(key in fields for key in ('common','direct_a','direct_b'))):
        questions.append('차고지 공차 이동비가 입력한 비용에 포함되나요, km 단가로 더하나요?')
    if fields.get('travel_mode')=='incremental':
        if 'travel_rate' not in fields:
            questions.append('공차 이동 단가를 원/km로 알려주세요.')
        if 'travel_payer' not in fields or fields['travel_payer']=='depot' and any(option+':depot' not in fields for option in cases):
            questions.append('공차 이동비의 부담 도시 또는 공동비 분담 방식과 필요한 차고지 소재지를 알려주세요.')
        if any(case['travel_km_total'] is None for case in cases.values()):
            questions.append('일일 공차 왕복 거리를 두 도시와 관할 밖 구간으로 나눠 알려주세요. 지나지 않는 구간은 0km/일로 입력할 수 있습니다.')
    if interested in ('depot','both') or fields.get('asset')=='cleaner':
        if 'asset' not in fields:
            questions.append('어떤 장비를 쓰나요? 노면 청소차나 분진흡입차라면 작업거리와 공차 이동을 구분해 비교할 수 있습니다.')
        elif fields['asset']=='cleaner':
            if any(key not in fields for key in ('work_a','work_b','avoided_a','avoided_b','work_factor','travel_factor')):
                questions.append('두 도시의 청소거리(km/일)와 거리당 PM10 회피량(kg/km), 작업과 공차의 배출계수(g/km)를 알려주세요.')
            if any(case['travel_km_total'] is None for case in cases.values()) and fields.get('travel_mode')!='incremental':
                questions.append('현재와 이전안의 일일 공차 왕복 거리를 각 도시와 관할 밖으로 나눠 알려주세요.')
    return dict(cases=cases,focus=focus,questions=questions)
