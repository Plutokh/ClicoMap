"""Scenario calculations for two earthwork sites sharing a haul approach."""

from math import isfinite


SPECS = {
    'trips':('하루 덤프트럭 통과','대/일'),
    'next_trips':('변경 후 하루 덤프트럭 통과','대/일'),
    'days':('평가 가동일','일'),
    'peak_a':('A 현장 첨두 도착률','대/시간'),
    'peak_b':('B 현장 첨두 도착률','대/시간'),
    'peak_shared':('공용 구간 동시 첨두 도착률','대/시간'),
    'sep_a_capacity':('A 세륜장 시간당 처리능력','대/시간'),
    'sep_b_capacity':('B 세륜장 시간당 처리능력','대/시간'),
    'shared_capacity':('공용 세륜장 시간당 처리능력','대/시간'),
    'sep_fixed':('개별안 2곳 고정비 합계','원'),
    'shared_fixed':('공용안 1곳 고정비','원'),
    'sep_unit':('개별안 대당 세륜 운영비','원/대'),
    'shared_unit':('공용안 대당 세륜 운영비','원/대'),
    'sep_idle':('개별안 대당 실제 공회전','분/대'),
    'shared_idle':('공용안 대당 실제 공회전','분/대'),
    'idle_factor':('공회전 배출계수','g/시간'),
    'traffic':('포장구간 하루 전체 교통량','대/일'),
    'length':('같은 포장구간 길이','km'),
    'fleet_weight':('포장구간 전체 차군 평균 중량','톤'),
    'speed':('포장구간 전체 차군 평균 속도','km/시간'),
    'silt_sep':('개별안 노면 실트부하','g/m²'),
    'silt_shr':('공용안 노면 실트부하','g/m²'),
    'base_mass':('중복 적용 전 기준 배출량','kg'),
    'pave':('포장 순차 감축률','%'),
    'wash':('세륜 순차 감축률','%'),
    'cover':('덮개 순차 감축률','%'),
}
INTS = {'trips','next_trips','days','traffic'}
IDLE_SPECIES = ('NOx','PM2.5','PM10','CO','CO2')
EPA_K = {'PM10':.62,'PM2.5':.15}
CONTROLS = ('pave','wash','cover')
CAPSS_SILT = {'일반국도':.06, '국가지원지방도':.08, '지방도':.12,
              '특광역시도(인천 외)':.06, '특광역시도(인천)':.1, '일반시도':.06}


def silt_reference(fields):
    grade=fields.get('silt_reference')
    if grade not in CAPSS_SILT or 'silt_sep' in fields:
        return None
    region=fields.get('region','')
    if region and (grade=='특광역시도(인천 외)' and '인천' in region
                   or grade=='특광역시도(인천)' and '인천' not in region):
        raise ValueError('선택한 CAPSS 특광역시도 분류와 대상 지역을 확인해 주세요.')
    return CAPSS_SILT[grade]


def assess(fields):
    for key,(label,unit) in SPECS.items():
        if key not in fields:
            continue
        value=fields[key]
        if not isfinite(value) or value<0 or unit=='%' and value>100 or key in INTS and value!=int(value):
            raise ValueError(label+'의 입력 범위 또는 단위를 확인해 주세요.')
    if fields.get('days')==0:
        raise ValueError('평가 가동일은 1일 이상이어야 합니다.')
    count,after,days=(fields.get(key) for key in ('trips','next_trips','days'))
    processed=count*days if count is not None and days is not None else None
    separate=[]
    for site in ('a','b'):
        maximum,arrival=fields.get(f'sep_{site}_capacity'),fields.get(f'peak_{site}')
        separate.append(maximum-arrival if maximum is not None and arrival is not None else None)
    shared=(fields['shared_capacity']-fields['peak_shared'] if {'shared_capacity','peak_shared'}<=fields.keys() else None)
    if {'peak_a','peak_b','peak_shared'}<=fields.keys():
        a,b,joint=(fields[key] for key in ('peak_a','peak_b','peak_shared'))
        if not max(a,b)<=joint<=a+b:
            raise ValueError('같은 비교 기간의 공용 동시 첨두는 두 현장 각각의 첨두 중 큰 값 이상, 두 첨두 합계 이하여야 합니다.')
    separate_ok=False if any(value is not None and value<0 for value in separate) else True if None not in separate else None
    shared_ok=None if shared is None else shared>=0
    plans={}
    for plan in ('sep','shared'):
        flat,unit,minutes=(fields.get(f'{plan}_{key}') for key in ('fixed','unit','idle'))
        factor=fields.get('idle_factor') if fields.get('idle_species') else None
        operating=processed*unit if processed is not None and unit is not None else None
        total=flat+operating if flat is not None and operating is not None else None
        increase=(after-count)*days*unit if None not in (count,after,days,unit) else None
        hourly=processed*minutes/60 if processed is not None and minutes is not None else None
        idle=hourly*factor/1000 if hourly is not None and factor is not None else None
        plans[plan]=dict(operating=operating,total=total,increase=increase,idle=idle,idle_hours=hourly)
    source=fields.get('road_species')
    road_ready=fields.get('dry_paved') and source in EPA_K
    public_silt=silt_reference(fields)
    for key,low,high in (('fleet_weight',1.8,38),('speed',1,88),('silt_sep',.03,400),('silt_shr',.03,400)):
        if road_ready and key in fields and not low<=fields[key]<=high:
            raise ValueError(f'{SPECS[key][0]}은 적용한 EPA 식의 검증 범위 {low:g}~{high:g} 안에서 입력해 주세요.')
    vkt=fields['traffic']*fields['length']*days if days is not None and {'traffic','length'}<=fields.keys() else None
    road={}
    for key in ('sep','shr'):
        value=fields.get('silt_'+key,public_silt if key=='sep' else None)
        ef=(EPA_K[source]*value**.91*fields['fleet_weight']**1.02
            if road_ready and value is not None and {'fleet_weight','speed'}<=fields.keys() else None)
        road[key]=dict(ef=ef,kg=ef*vkt/1000 if ef is not None and vkt is not None else None)

    remaining=fields.get('base_mass')
    stages=[]
    if remaining is not None and fields.get('same_stream') and all(key in fields for key in CONTROLS):
        for key in CONTROLS:
            removed=remaining*fields[key]/100
            stages.append(dict(key=key,before=remaining,removed=removed,remaining=remaining-removed))
            remaining-=removed
    if not stages:
        remaining=None
    return dict(processed=processed,separate_margin=separate,shared_margin=shared,separate_ok=separate_ok,shared_ok=shared_ok,
                plans=plans,road=road,vkt=vkt,stages=stages,remaining=remaining,
                removed=fields['base_mass']-remaining if remaining is not None else None)


def missing(fields,work):
    mode=fields['mode']
    questions={
        'trips':'두 현장 합계로 하루에 세륜을 통과하는 차량은 몇 대인가요?',
        'next_trips':'변경 후 하루 세륜 통과 차량은 몇 대인가요?',
        'days':'두 안을 같은 가동일수로 비교할 때 총 며칠인가요?',
        'sep_fixed':'두 개별 시설의 해당 기간 고정비를 합치면 얼마인가요?',
        'shared_fixed':'공용 시설 한 곳의 같은 기간 고정비는 얼마인가요?',
        'sep_unit':'개별안의 대당 세륜 운영비는 얼마인가요?',
        'shared_unit':'공용안의 대당 세륜 운영비는 얼마인가요?',
        'sep_idle':'개별안에서 대당 실제 시동을 켠 채 정차한 분수를 알려주세요.',
        'shared_idle':'공용안에서 대당 실제 시동을 켠 채 정차한 분수를 알려주세요.',
        'idle_species':'공회전 배출은 어느 물질로 비교할까요?',
        'idle_factor':'같은 차량군의 해당 물질 공회전 배출계수 g/시간을 알려주세요.',
        'peak_a':'A 현장의 시간당 첨두 세륜 도착률은 얼마인가요?',
        'peak_b':'B 현장의 시간당 첨두 세륜 도착률은 얼마인가요?',
        'peak_shared':'두 현장이 겹치는 시간대에 공용으로 들어오는 최대 차량은 시간당 몇 대인가요?',
        'sep_a_capacity':'A 세륜장의 유효 시간당 처리능력을 알려주세요.',
        'sep_b_capacity':'B 세륜장의 유효 시간당 처리능력을 알려주세요.',
        'shared_capacity':'공용 세륜장의 유효 시간당 처리능력을 알려주세요.',
        'dry_paved':'같은 포장도로와 건조 조건의 비교인가요?',
        'road_species':'같은 포장도로의 재비산을 PM10 또는 PM2.5 중 어느 물질로 볼까요?',
        'traffic':'영향 구간의 덤프트럭을 포함한 전체 일 교통량을 알려주세요.',
        'length':'두 안의 동일한 포장 영향 구간 길이는 몇 km인가요?',
        'fleet_weight':'그 구간을 통과하는 전체 차군의 평균 차량 중량을 알려주세요.',
        'speed':'그 구간을 통과하는 전체 차군의 평균 속도를 알려주세요.',
        'silt_sep':'개별안의 포장도로 노면 실트부하를 g/m²로 알려주세요. 관측이 없다면 “개별안 CAPSS 일반시도 적용”처럼 도로 등급을 선택할 수 있습니다.',
        'silt_shr':'공용안의 동일 구간 노면 실트부하를 g/m²로 알려주세요.',
        'same_stream':'세 대책이 같은 배출에 순차 적용되고 각 감축률의 분모가 남은 배출로 맞춰져 있나요?',
        'base_mass':'같은 기간, 같은 배출원의 시작 배출량은 몇 kg인가요?',
    }
    if mode=='attribution':
        return (), ''
    if mode=='growth':
        for key in ('trips','next_trips','days'):
            if key not in fields:
                return (key,),questions[key]
        if not any(key in fields for key in ('sep_unit','shared_unit')):
            return ('sep_unit','shared_unit'),'비교할 안의 대당 세륜 운영비를 알려주세요. 같은 기간 고정비를 유지하는 경우의 증가분을 계산합니다.'
        return (), ''
    if mode=='combined':
        for key in ('same_stream','base_mass'):
            if not fields.get(key) and (key!='base_mass' or key not in fields):
                return (key,),questions[key]
        absent=tuple(key for key in CONTROLS if key not in fields)
        return (absent,'순서대로 포장·세륜·덮개가 앞 단계의 남은 배출을 각각 몇 % 줄이는지 알려주세요.') if absent else ((), '')
    if mode=='road':
        order=('dry_paved','road_species','days','traffic','length','fleet_weight','speed','silt_sep','silt_shr')
    elif mode=='idle':
        order=('trips','days','idle_species','sep_idle','shared_idle','idle_factor')
    else:
        order=('trips','days','sep_unit','shared_unit','sep_fixed','shared_fixed',
               'peak_a','peak_b','peak_shared','sep_a_capacity','sep_b_capacity','shared_capacity')
    for key in order:
        if key=='silt_sep' and silt_reference(fields) is not None:
            continue
        if key not in fields or key=='dry_paved' and not fields[key]:
            return (key,),questions[key]
    return (), ''
