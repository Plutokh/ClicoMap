"""Plan short and extended post-flood cleanup and compare eligible observations."""

from math import fsum, isfinite


MIN_HOURS = 18
MATCHED = '같은 입경·평균시간과 동시간 대조 확인'
SPECS = {
    'short':('단기안 작업일수','일'), 'long':('연장안 작업일수','일'),
    'day_cost':('두 안 공통 하루 작업비','원'), 'fixed':('공통 1회 출동비','원'),
    'collection_days':('수거량 관측 예정일','일'), 'min_hours':('일평균 최소 유효시간','시간'),
    'rain_max':('강수 허용 상한','mm'), 'traffic_max':('교통량 변화 허용률','%'),
    'rain_pre':('청소 전 강수량','mm'), 'rain_post':('청소 후 강수량','mm'),
    **{f'{site}_{when}_{kind}':(f'{name} {phase} {label}',unit)
       for site,name in (('treated','청소구간'),('control','대조구간'))
       for when,phase in (('pre','전'),('post','후'))
       for kind,label,unit in (('pm','PM10','µg/m³'),('traffic','교통량','대'))},
}
MODE_KEYS = {
    'cost':('short','long','day_cost','fixed'),
    'collection':('collection_days',), 'weekly':('min_hours',),
    'adjustment':tuple(key for key in SPECS if key.startswith(('rain_','traffic_','treated_','control_'))),
}
CLOCKS = {'reading_min':'첫날 측정기 시각', 'work_min':'첫날 실제 청소 시작 시각'}
OBSERVATION = {'pm':('일평균 PM10','µg/m³'),'hours':('유효시간','시간')}
INTEGER = {'short','long','collection_days','min_hours',*(key for key in SPECS if key.endswith('_traffic'))}


def _number(value,label,hi=1e12,lo=0,integer=False):
    if (type(value) not in (int,float) or not isfinite(value) or not lo<=value<=hi
            or integer and value!=int(value)):
        raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')


def _cost(fields):
    out = {}
    if {'short','long'}<=fields.keys():
        if fields['short']>=fields['long']:
            raise ValueError('단기안과 연장안은 각각 짧은 작업일수와 긴 작업일수를 알려주세요.')
        out['extra_days'] = fields['long']-fields['short']
        if 'day_cost' in fields:
            out['variable'] = {plan:fields[plan]*fields['day_cost'] for plan in ('short','long')}
            out['extra_cost'] = out['extra_days']*fields['day_cost']
            if 'fixed' in fields:
                out['totals'] = {plan:value+fields['fixed'] for plan,value in out['variable'].items()}
    if set(CLOCKS)<=fields.keys():
        out['time_difference'] = fields['reading_min']-fields['work_min']
    return out


def _collection(fields):
    rows = fields.get('collected',{})
    days = fields.get('collection_days')
    if any(not 1<=int(index)<=(days or 365) for index in rows):
        raise ValueError('수거 기록 일차가 관측 예정일을 넘습니다. 같은 집계 창으로 입력해 주세요.')
    for index,value in rows.items():
        _number(value,index+'일차 수거 질량',hi=1e9)
    out = dict(count=len(rows),known=fsum(rows.values()) if rows else None,days=days)
    if days and len(rows)==days:
        total = out['known']
        out.update(total=total,first=rows['1'])
        if total>0:
            out['first_share'] = 100*rows['1']/total
        limits = (fields.get('short'),fields.get('long'))
        if None not in limits and limits[1]<=days:
            prefix = fsum(rows[str(index)] for index in range(1,int(limits[0])+1))
            extended = fsum(rows[str(index)] for index in range(1,int(limits[1])+1))
            out.update(short_sum=prefix,long_sum=extended,additional=extended-prefix)
    return out


def _weekly(fields):
    rows = fields.get('daily',{})
    if any(not 1<=int(index)<=7 for index in rows):
        raise ValueError('주간 관측은 같은 주의 1~7일차로 알려주세요.')
    limit = fields.get('min_hours',MIN_HOURS)
    used, dropped = {}, {}
    for index in range(1,8):
        values = rows.get(str(index),{})
        for key,value in values.items():
            _number(value,OBSERVATION[key][0],hi=24 if key=='hours' else 1e5,integer=key=='hours')
        if 'pm' in values and values.get('hours',0)>=limit:
            used[str(index)] = values['pm']
        else:
            dropped[str(index)] = '기록 없음' if not values else '농도 또는 유효시간 확인 필요' if len(values)<2 else '유효시간 부족'
    total = fsum(used.values()) if used else None
    return dict(limit=limit,used=used,dropped=dropped,total=total,days=len(used),mean=total/len(used) if used else None)


def _adjustment(fields):
    out = {}
    for site in ('treated','control'):
        pre,post = (fields.get(f'{site}_{side}_pm') for side in ('pre','post'))
        if None not in (pre,post):
            out[site] = pre-post
    if not set(MODE_KEYS['adjustment'])<=fields.keys() or not fields.get('matched'):
        return out
    out['rain_ok'] = max(fields['rain_pre'],fields['rain_post'])<=fields['rain_max']
    changes = {}
    for site in ('treated','control'):
        pre,post = (fields[f'{site}_{side}_traffic'] for side in ('pre','post'))
        changes[site] = 100*(post-pre)/pre if pre else 0 if post==0 else None
    out['traffic_changes'] = changes
    out['traffic_ok'] = all(x is not None and abs(x)<=fields['traffic_max'] for x in changes.values())
    if out['rain_ok'] and out['traffic_ok']:
        out['adjusted'] = out['treated']-out['control']
    return out


def assess(fields):
    for key,(label,unit) in SPECS.items():
        if key in fields:
            cap = {'일':365,'시간':24,'%':1e5,'mm':2000,'µg/m³':1e5}.get(unit,1e12)
            _number(fields[key],label,hi=cap,lo=1 if unit in ('일','시간') else 0,integer=key in INTEGER)
    for key,label in CLOCKS.items():
        if key in fields:
            _number(fields[key],label,hi=1439,integer=True)
    return {'cost':_cost,'collection':_collection,'weekly':_weekly,'adjustment':_adjustment}[fields['mode']](fields)


def missing(fields,work):
    mode = fields['mode']
    if mode=='cost':
        if not {'short','long'}<=fields.keys():
            return ('short','long'),'단기안과 연장안을 각각 며칠 작업하는 안으로 볼까요?'
        if 'day_cost' not in fields:
            return ('day_cost',),'두 안의 하루 작업비는 얼마인가요? 공통 1회 출동비가 따로 있으면 함께 알려주세요.'
        if 'fixed' not in fields:
            return ('fixed',),'총액을 보려면 별도 1회 출동비를 알려주세요. 하루 작업비에 포함됐으면 출동비 0원으로 확인해 주세요.'
        if 'reading_min' in fields and 'work_min' not in fields:
            return ('work_min',),'측정 시각과 비교할 첫날 실제 청소 시작 시각을 알려주세요.'
    if mode=='collection':
        if 'collection_days' not in fields:
            return ('collection_days',),'수거량을 평가할 관측 기간은 며칠인가요? 첫날부터 실제 일별 수거량도 kg으로 입력할 수 있습니다.'
        if 'total' not in work:
            return ('collected',),'수거량을 확인한 일차와 kg을 알려주세요. 예를 들어 1일차 수거량 480kg입니다. 빠진 날은 따로 표시합니다.'
    if mode=='weekly' and not fields.get('daily'):
        return ('daily',),'같은 지점·같은 주의 일평균 PM10과 유효시간을 입력해 주세요. 예를 들어 1일차 PM10 42µg/m³, 유효시간 24시간입니다.'
    if mode=='adjustment':
        keys = tuple(key for key in MODE_KEYS[mode] if key not in fields)
        if keys:
            return keys,'청소구간·대조구간 각각의 전후 PM10과 교통량, 같은 두 시간대에 적용할 강수량을 알려주세요. 비교에 허용할 강수량과 교통량 변화도 정해 주세요.'
        if not fields.get('matched'):
            return ('matched',),'두 구간은 같은 입경·평균시간의 자료이고 대조구간도 청소구간과 같은 전후 시간대인가요?'
    return (),''
