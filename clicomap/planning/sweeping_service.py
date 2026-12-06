"""Compare declared municipal sweeping plans without inventing local inputs."""

from math import isclose, isfinite

from .construction_dust import overlap


PLANS = {'school':'학교 우선안','market':'상업가로 우선안'}
PARTS = {'school':'학교 청소거리','market':'상업가로 청소거리','move':'공차 거리'}
STRIPS = {'same':'같은 띠를 반복 청소', 'separate':'서로 겹치지 않는 띠 청소'}
SPECS = {
    'vehicles':('청소 장비','대'), 'total_km':('하루 차량군 총 주행거리','km'),
    **{f'{plan}_{part}':(f'{label} {name}','km') for plan,label in PLANS.items() for part,name in PARTS.items()},
    'school_rate':('학교 추가 청소 PM10 감축계수','kg/km'),
    'market_rate':('상업가로 추가 청소 PM10 감축계수','kg/km'),
    'before_days':('기존 주간 운행일','일'), 'after_days':('변경 주간 운행일','일'),
    'weeks':('연간 실제 운행주','주'), 'day_cost':('차량군 하루 변동비','원'), 'fixed':('연간 공통 고정비','원'),
    'collection':('현장 수거량','kg'), 'cleanup_km':('수거 기록의 실제 청소거리','km'),
    'before_tire':('전 타이어 좌우 평균','µg/m³'), 'before_bg':('전 배경 PM10','µg/m³'),
    'after_tire':('후 타이어 좌우 평균','µg/m³'), 'after_bg':('후 배경 PM10','µg/m³'),
    **{f'{side}_{channel}':(f'{label} {name} 타이어 PM10','µg/m³')
       for side,label in (('before','전'),('after','후')) for channel,name in (('left','왼쪽'),('right','오른쪽'))},
    'segment':('같은 구간 편도 길이','km'), 'roundtrips':('같은 구간 왕복','회'),
    'passes':('실제 청소 통과','회'), 'swath':('한 번 청소 폭','m'), 'unique_width':('중복 제거 실제 청소 폭','m'),
}
WINDOWS = {'blocked_window':'운행 금지 시간', 'school_window':'학교 우선안 운행 시간', 'market_window':'상업가로 우선안 운행 시간'}
MATCHED = '동일 구간·차로·속도·기상·평균시간 조건 확인'
COUNTS = {'vehicles':(1,10000),'before_days':(0,7),'after_days':(0,7),'weeks':(1,53),'roundtrips':(1,1000),'passes':(0,2000)}
KEYS = {
    'routes':('total_km',*(f'{plan}_{part}' for plan in PLANS for part in PARTS), 'school_rate','market_rate'),
    'annual':('before_days','after_days','weeks','day_cost','fixed'),
    'verification':('collection','cleanup_km','before_tire','before_bg','after_tire','after_bg',
                    *(f'{side}_{channel}' for side in ('before','after') for channel in ('left','right'))),
    'geometry':('segment','roundtrips','passes','swath','unique_width'),
}


def assess(fields):
    for key,(label,unit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        low,high = COUNTS.get(key,(0,1e12 if unit=='원' else 100_000))
        if (type(value) not in (int,float) or not isfinite(value) or not low<=value<=high or
                key in COUNTS and value!=int(value) or key in ('cleanup_km','segment','swath') and value==0):
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    for key,label in WINDOWS.items():
        if key in fields and not 0<=fields[key][0]<fields[key][1]<=1440:
            raise ValueError(f'{label}의 시작과 종료를 같은 날 안에서 알려주세요.')
    calculators = {'routes':_routes,'annual':_annual,'verification':_verification,'geometry':_geometry}
    return calculators[fields['mode']](fields)


def _routes(fields):
    target = fields.get('total_km')
    blocked = fields.get('blocked_window')
    result = dict(totals={}, reconciled={}, overlaps={})
    for plan in PLANS:
        distances = [fields.get(f'{plan}_{part}') for part in PARTS]
        if None not in distances:
            total = sum(distances)
            result['totals'][plan] = total
            if target is not None:
                result['reconciled'][plan] = isclose(total,target,rel_tol=0,abs_tol=1e-8)
        if blocked and (window:=fields.get(f'{plan}_window')):
            result['overlaps'][plan] = overlap(blocked,window)
    if len(result['reconciled'])==len(PLANS) and all(result['reconciled'].values()):
        gains = {part:fields[f'school_{part}']-fields[f'market_{part}'] for part in ('school','market')}
        result['gains'] = gains
        clear = not fields.get('rush') or len(result['overlaps'])==len(PLANS) and not any(result['overlaps'].values())
        if clear and {'school_rate','market_rate'}<=fields.keys():
            result['pm10'] = sum(gains[part]*fields[f'{part}_rate'] for part in gains)
    return result


def _annual(fields):
    result = {}
    if all(key in fields for key in KEYS['annual'][:3]):
        before,after = (fields[f'{option}_days']*fields['weeks'] for option in ('before','after'))
        result.update(before=before,after=after)
        if 'day_cost' in fields:
            rate, fixed = fields['day_cost'], fields.get('fixed')
            result.update(saved=(before-after)*rate,before_variable=before*rate,after_variable=after*rate)
            if fixed is not None:
                result.update(before_total=before*rate+fixed,after_total=after*rate+fixed)
    return result


def _verification(fields):
    result = {'tire_means':{}}
    if {'collection','cleanup_km'}<=fields.keys():
        result['yield_kg_km'] = fields['collection']/fields['cleanup_km']
    means = result['tire_means']
    for side in ('before','after'):
        left,right,direct = (fields.get(f'{side}_{key}') for key in ('left','right','tire'))
        if direct is not None:
            means[side] = direct
        elif None not in (left,right):
            means[side] = (left+right)/2
    if fields.get('matched') and len(means)==2 and {'before_bg','after_bg'}<=fields.keys():
        before,after = (means[side]-fields[f'{side}_bg'] for side in ('before','after'))
        result.update(before_pm10=before,after_pm10=after,contrast=before-after)
    return result


def _geometry(fields):
    if fields.get('strips') not in (None,*STRIPS):
        raise ValueError('청소 궤적의 겹침을 확인해 주세요.')
    segment,trips,passes,swath,unique = (fields.get(key) for key in KEYS['geometry'])
    result = {}
    if trips is not None and passes is not None and passes>2*trips:
        raise ValueError('청소 통과 횟수는 왕복 횟수의 두 배를 넘을 수 없습니다.')
    if segment is None or trips is None:
        return result
    result['drive_km'] = segment*2*trips
    if passes is None:
        return result
    result['clean_km'] = segment*passes
    if passes==0:
        if unique:
            raise ValueError('청소 통과가 0회라면 실제 청소 폭은 0m입니다.')
        result.update(unique_area=0,pass_area=0,applied_width=0)
    elif swath is not None:
        cumulative = swath*passes
        result['pass_area'] = segment*1000*cumulative
        width = swath if passes==1 or fields.get('strips')=='same' else cumulative if fields.get('strips')=='separate' else unique
        if unique is not None and (not swath-1e-8<=unique<=cumulative+1e-8 or not isclose(width,unique,abs_tol=1e-8)):
            raise ValueError('실제 폭은 한 번 청소 폭과 누적 청소 폭 사이에서 궤적의 겹침 조건과 일치해야 합니다.')
        if width is not None:
            result.update(unique_area=segment*1000*width,applied_width=width)
    elif unique is not None:
        result.update(unique_area=segment*1000*unique,applied_width=unique)
    return result


def missing(fields,work):
    mode = fields['mode']
    if mode=='routes':
        if 'total_km' not in fields:
            return ('total_km',),'두 대안에 공통으로 적용할 하루 차량군 총 주행거리는 몇 km인가요?'
        for plan,label in PLANS.items():
            keys = tuple(f'{plan}_{part}' for part in PARTS)
            needed = tuple(key for key in keys if key not in fields)
            if needed:
                return needed,f'{label}의 '+', '.join(SPECS[key][0].removeprefix(label+' ') for key in needed)+'를 km로 알려주세요.'
            if not work['reconciled'][plan]:
                return keys,f'{label}의 세 거리 합계가 공통 총 주행거리와 다릅니다. 적용할 거리를 확인해 주세요.'
        if fields.get('rush'):
            for key,label in WINDOWS.items():
                if key not in fields:
                    return (key,),f'{label}의 시작과 종료는 몇 시인가요? 예를 들어 07:00~09:00입니다.'
    if mode=='annual':
        for key in KEYS[mode][:4]:
            if key not in fields:
                label,unit = SPECS[key]
                return (key,),f'{label} 값은 몇 {unit}인가요?'
    if mode=='verification' and (set(KEYS[mode][2:])&fields.keys() or fields.get('matched')):
        keys = []
        for side in ('before','after'):
            channels = (f'{side}_left',f'{side}_right')
            if side not in work['tire_means']:
                if set(channels)&fields.keys():
                    keys.extend(key for key in channels if key not in fields)
                else:
                    keys.append(side+'_tire')
            if side+'_bg' not in fields:
                keys.append(side+'_bg')
        if keys:
            names = ', '.join(SPECS[key][0] for key in keys)
            return tuple(keys),f'빠진 값은 {names}입니다. µg/m³로 알려주세요. 좌우 원시값이 있으면 평균도 계산할 수 있습니다.'
        if not fields.get('matched'):
            return ('matched',),'전후를 동일 구간·차로·속도·기상·평균시간 조건에서 비교했나요?'
    if mode=='geometry':
        for key in KEYS[mode][:3] if fields.get('passes')==0 else KEYS[mode][:4]:
            if key not in fields:
                label,unit = SPECS[key]
                return (key,),f'{label}을 {unit} 단위로 알려주세요.'
        if 'unique_area' not in work:
            return ('strips',),'청소 띠가 같은 곳인지, 서로 겹치지 않는지, 일부 겹친다면 중복을 뺀 실제 폭이 몇 m인지 알려주세요.'
    return (),''
