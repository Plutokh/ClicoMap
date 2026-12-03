"""Compare cleaning coverage, matched traffic, and two-input resuspension scenarios."""

from datetime import date
from math import isfinite

from .paved_road_reference import checked_paved_factors

CORRIDORS = {'a':'통근로','b':'화물로'}
GEOMETRY = {
    'length':('도로 길이','km'), 'lanes':('대상 방향 전체 차로','차로'),
    'clean_lanes':('회당 같은 길이를 청소할 차로','차로'), 'mass':('공통 날짜 직접 PM10 감축','kg'),
}
ALIGNMENT = {'clean_span':'청소구간 거리표','sensor_span':'센서 대표구간 거리표'}
DATE_FIELDS = {'a_dates':'통근로 관측일','b_dates':'화물로 관측일'}
COMMON_AXIS = '같은 도로·방향·거리표 원점 확인'
MATCHED_MASS = '공통 날짜·청소 작업 범위의 직접 PM10 질량 확인'
AP42 = '건조 포장도로 AP-42 참고식 적용'
SILT_FIXED = '기준과 변경의 실트부하를 같은 값으로 고정'
TRAFFIC = {
    'length':('대상 차로 길이','km'), 'light_weight':('경량차 평균 운행중량','톤'), 'heavy_weight':('화물차 평균 운행중량','톤'),
    **{f'{side}_{name}':(label+' '+term,unit) for side,label in (('before','기준'),('after','변경')) for name,term,unit in (
        ('light','차로 경량차 통과','대'),('heavy','차로 화물차 통과','대'),('silt','실트부하','g/m²'),
        ('speed','평균 속도','km/h'),('weight','전체 차군 평균중량','톤'),('vkt','교통 주행량','대·km'))},
}
COMPARE = {'passes':('두 도로 공통 청소 횟수','회'),
           **{f'{side}_{key}':(label+' '+term,unit) for side,label in CORRIDORS.items() for key,(term,unit) in GEOMETRY.items()}}
COMMON_TRAFFIC = ('before_silt','after_silt','before_speed','after_speed')
LANE = ('length','before_light','before_heavy','after_light','after_heavy','light_weight','heavy_weight',*COMMON_TRAFFIC)
DECOMPOSE = ('before_vkt','after_vkt','before_weight','after_weight',*COMMON_TRAFFIC)
MODE_KEYS = {'compare':tuple(COMPARE),'alignment':(), 'lane':LANE,'decompose':DECOMPOSE}
SPECS = {**TRAFFIC,**COMPARE}
INTEGER = {'passes',*(k for k in COMPARE if k.endswith('_lanes')),*(k for k in LANE if k.endswith(('_light','_heavy')))}
SPECIES = {'PM10':'PM10','PM2.5':'PM25'}


def _validate(fields):
    for key in MODE_KEYS[fields['mode']]:
        if key not in fields:
            continue
        val = fields[key]
        unit = SPECS[key][1]
        minimum = (1 if key in ('passes','a_lanes','b_lanes') else -1e8 if key.endswith('_mass') else 0)
        maximum = 50 if unit=='차로' else 1e12
        if (type(val) not in (int,float) or not isfinite(val) or not minimum<=val<=maximum
                or key in INTEGER and int(val)!=val or unit in ('km','톤') and val==0):
            raise ValueError(SPECS[key][0]+'의 단위와 값 범위를 확인해 주세요.')


def _compare(fields):
    out = {'roads':{}}
    dates = {side:sorted({date.fromisoformat(day).isoformat() for day in fields[side+'_dates']})
             for side in CORRIDORS if side+'_dates' in fields}
    if len(dates)==2:
        out['dates'] = sorted(set(dates['a']) & set(dates['b']))
        out['unmatched'] = {side:sorted(set(days)-set(out['dates'])) for side,days in dates.items()}
    for side,label in CORRIDORS.items():
        n,clean,length = (fields.get(side+'_'+key) for key in ('lanes','clean_lanes','length'))
        if fields.get(side+'_all_lanes') and clean is None:
            clean = n
        if n is not None and clean is not None and clean>n:
            raise ValueError(label+'의 청소 차로 수가 같은 방향의 전체 차로 수를 넘었습니다.')
        if None in (n,clean,length):
            continue
        road = dict(lanes=clean,capacity=length*n,one_pass=length*clean,share=100*clean/n)
        if 'passes' in fields:
            road['activity'] = road['one_pass']*fields['passes']
            if road['activity'] and out.get('dates') and fields.get('matched_mass') and side+'_mass' in fields:
                road['intensity'] = fields[side+'_mass']/road['activity']
        out['roads'][side] = road
    return out


def _alignment(fields):
    for key,label in ALIGNMENT.items():
        if key in fields and not (len(fields[key])==2 and 0<=fields[key][0]<fields[key][1]<=1_000_000_000):
            raise ValueError(label+'의 시작과 끝을 같은 거리표의 m로 알려주세요.')
    if not fields.get('axis') or not set(ALIGNMENT)<=fields.keys():
        return {}
    a,b = fields['clean_span'],fields['sensor_span']
    shared = max(0,min(a[1],b[1])-max(a[0],b[0]))
    return dict(shared=shared,clean_only=a[1]-a[0]-shared,sensor_only=b[1]-b[0]-shared,
                clean_share=100*shared/(a[1]-a[0]))


def _lane_activity(fields):
    traffic = {}
    for side in ('before','after'):
        light,heavy = (fields.get(f'{side}_{kind}') for kind in ('light','heavy'))
        if None in (light,heavy):
            continue
        count = light+heavy
        part = traffic[side] = dict(count=count,light=light,heavy=heavy)
        if 'length' in fields:
            part['vkt'] = fields['length']*count
        if count and {'light_weight','heavy_weight'}<=fields.keys():
            part['weight'] = (light*fields['light_weight']+heavy*fields['heavy_weight'])/count
    return traffic


def _mass(fields,traffic,factors):
    if not fields.get('ap42') or len(traffic)!=2:
        return {}
    silt = [fields.get('before_silt'),fields.get('before_silt' if fields.get('same_silt') else 'after_silt')]
    states = [traffic.get(side,{}) for side in ('before','after')]
    if None in silt or not all('vkt' in part and ('weight' in part or part['vkt']==0) for part in states):
        return {}
    speeds = [fields.get(side+'_speed') for side,part in zip(('before','after'),states) if part['vkt']]
    if None in speeds:
        return {}
    factors = checked_paved_factors(factors)
    weights = [part.get('weight',0)*1000/factors['kg_per_short_ton'] for part in states]
    for name,values,limits,unit in (('실트부하',silt,'silt_g_m2_range','g/m²'),('평균 속도',speeds,'speed_kph_range','km/h'),
                               ('전체 차군 평균중량 환산값',[weight for part,weight in zip(states,weights) if part['vkt']],
                                'weight_short_ton_range','short ton')):
        low,high = factors[limits]
        if any(not low<=value<=high for value in values):
            raise ValueError(f'{name}은 AP-42 시험 범위 {low:g}–{high:g} {unit} 안에서 계산합니다.')
    estimates = {}
    species = fields.get('species','PM10')
    k = factors['k_g_vkt'][SPECIES[species]]
    sl_exp,w_exp = factors['silt_exponent'],factors['weight_exponent']
    for i,loading in enumerate(silt):
        for j,(part,weight) in enumerate(zip(states,weights)):
            key = f'{i}{j}'
            if part['vkt']==0:
                estimates[key] = 0
            else:
                factor = k*loading**sl_exp*weight**w_exp
                estimates[key] = factor*part['vkt']/1000
    e = estimates
    return dict(emissions=e,weights=weights,silt=silt,species=species,k=k,sl_exp=sl_exp,w_exp=w_exp,
                change=e['11']-e['00'],clean=((e['00']-e['10'])+(e['01']-e['11']))/2,
                traffic_effect=((e['00']-e['01'])+(e['10']-e['11']))/2)


def assess(fields, *, paved_factors=None):
    _validate(fields)
    if fields['mode']=='compare':
        return _compare(fields)
    if fields['mode']=='alignment':
        return _alignment(fields)
    if fields['mode']=='lane':
        traffic = _lane_activity(fields)
    else:
        traffic = {side:{key:fields[f'{side}_{key}'] for key in ('vkt','weight') if f'{side}_{key}' in fields}
                   for side in ('before','after')}
    return dict(traffic=traffic,**_mass(fields,traffic,paved_factors))


def missing(fields,work):
    mode = fields['mode']
    if mode=='alignment':
        if not fields.get('axis'):
            return ('axis',),'같은 도로·방향에서 같은 거리표 원점을 쓰나요? 도로가 다르면 노선 위치부터 대조해 주세요.'
        for key,label in ALIGNMENT.items():
            if key not in fields:
                return (key,),f'{label}의 시작과 끝을 m로 알려주세요. 예를 들어 0–800m입니다.'
    elif mode=='compare':
        needed = tuple(key for key in DATE_FIELDS if key not in fields)
        if fields.get('same_dates') and needed:
            return needed,'통근로와 화물로의 실제 관측일을 각각 알려주세요. YYYY-MM-DD 형태로 입력하면 공통 날짜만 고릅니다.'
        if len(work['roads'])<len(CORRIDORS):
            keys = tuple(f'{side}_{key}' for side in CORRIDORS if side not in work['roads'] for key in ('length','lanes','clean_lanes')
                         if f'{side}_{key}' not in fields and not (key=='clean_lanes' and fields.get(side+'_all_lanes')))
            return keys,'각 도로의 길이(km), 같은 방향 전체 차로 수와 1회에 실제 청소할 차로 수를 알려주세요.'
        if 'passes' not in fields:
            return ('passes',),'두 도로에서 같은 기간에 각각 몇 회 청소하나요?'
        if work.get('dates') and any(side+'_mass' in fields for side in CORRIDORS) and not fields.get('matched_mass'):
            return ('matched_mass',),'두 감축량은 공통 날짜의 동일한 작업 범위에서 집계한 직접 PM10 질량인가요?'
        if any(side+'_mass' in fields for side in CORRIDORS) and 'dates' not in work:
            return tuple(key for key in DATE_FIELDS if key not in fields),'청소 전후 PM10 질량의 집계일을 도로별로 확인해 주세요.'
    else:
        sequence = (LANE[:7] if mode=='lane' else DECOMPOSE[:4])
        keys = tuple(key for key in sequence if key not in fields and not (
            mode=='decompose' and key.endswith('_weight') and fields.get(key.replace('_weight','_vkt'))==0))
        if keys:
            return keys,('대상 차로 길이와 같은 기간의 기준·변경 경량차 및 화물차 통과 대수, 두 차군의 평균 운행중량을 알려주세요.'
                         if mode=='lane' else '같은 구간·기간의 기준·변경 교통 주행량(대·km)과 각 전체 차군 평균중량(톤)을 알려주세요.')
        if not fields.get('ap42'):
            return ('ap42',),'같은 구간의 건조 포장도로 조건을 확인하고 AP-42 참고식으로 예비 추정할까요?'
        for key in COMMON_TRAFFIC:
            if key=='after_silt' and fields.get('same_silt'):
                continue
            if key.endswith('_speed') and work['traffic'].get(key.split('_')[0],{}).get('vkt')==0:
                continue
            if key not in fields:
                label,unit = SPECS[key]
                return (key,),f'{label}을 {unit}로 알려주세요.'
    return (),''
