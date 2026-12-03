"""Cost, paired emissions and missing-data checks for one aggregate stockpile."""

from math import isfinite, prod

from .port_budget import PM10_FRACTION, erosion


POLLUTANTS = ('PM10','PM2.5')
PLANS = {'screen':'이동식 밀폐막','mist':'작업 구역 물 분무'}
SOURCES = {'drop':'상하차','wind':'표면 풍식'}
STAGES = ('screen_rate','mist_rate','height_rate')
RECORDS_ONLY = '직접 측정·결산값만 사용'
SCENARIO = '가정과 모형 추정도 허용'
DISJOINT = '상하차와 표면 풍식은 중복 없는 같은 기간의 배출원'
SEQUENTIAL = '같은 배출원에서 밀폐막·분무·높이 순서로 남은 배출 기준'
DRY_WIND = 'AP-42 건조 표면 풍식 추정 적용'
PAIRED = '같은 입경·시각·평균시간의 상풍·하풍 관측'

SPECS = {
    'months':('비교 운영기간','개월'),
    **{f'{key}_{stage}':(label+' '+name,'원') for key,label in PLANS.items()
       for stage,name in (('install','설치비'),('operate','기간 운영비'))},
    **{f'{source}_{stage}':(f'{name} {side} 직접 PM10','kg') for source,name in SOURCES.items()
       for stage,side in (('base','기준'),('joint','동시 시행 후'))},
    'single_base':('같은 배출원 기준 직접 PM10','kg'),
    'screen_rate':('밀폐막 순차 저감률','%'),
    'mist_rate':('분무 순차 저감률','%'),
    'height_rate':('높이 제한 순차 저감률','%'),
    'days':('평가 작업일','일'),
    'wind_days':('풍속 유효일','일'),
    'moist_days':('수분 유효일','일'),
    'matched_days':('풍속과 수분 동시 유효일','일'),
    'episodes':('동일 조건 독립 교란 구간','회'),
    **{f'{side}_{key}':(f'{label} {name}',unit) for side,label in (('base','기존 더미'),('height','높이 제한 더미'))
       for key,name,unit in (('area','건조 노출면적','m²'),('u','표면 마찰속도','m/s'),('ut','임계 마찰속도','m/s'))},
    'upwind':('상풍 센서 농도','µg/m³'),
    'downwind':('하풍 센서 농도','µg/m³'),
}
KEYS = {
    'cost':('months','screen_install','screen_operate','mist_install','mist_operate'),
    'combined':('drop_base','drop_joint','wind_base','wind_joint'),
    'sequence':('single_base',*STAGES),
    'coverage':('days','wind_days','moist_days','matched_days'),
    'wind':('episodes','base_area','base_u','base_ut','height_area','height_u','height_ut'),
    'monitor':('upwind','downwind'),
}
INTEGER = {'months','days','wind_days','moist_days','matched_days','episodes'}
PROVENANCE = set(KEYS['cost'][1:]) | set(KEYS['combined']) | set(KEYS['sequence']) | set(KEYS['monitor'])


def allowed(fields,key):
    if fields.get('records_only') and key in PROVENANCE and key not in fields.get('observed',()):
        return None
    return fields.get(key)


def _delta(before,after):
    return before-after if None not in (before,after) else None


def assess(fields):
    for key,(label,unit) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        if (not isfinite(value) or not 0 <= value <= 1e13 or key in INTEGER and value!=int(value)
                or unit=='%' and value>100 or unit=='m/s' and value>100 or key in ('months','days','episodes') and value==0):
            raise ValueError(label+'의 값과 단위를 확인해 주세요.')
    costs = {}
    for key in PLANS:
        install, operation = (allowed(fields,f'{key}_{stage}') for stage in ('install','operate'))
        costs[key] = install+operation if None not in (install,operation,fields.get('months')) else None
    emissions = {}
    for key in SOURCES:
        before, after = (allowed(fields,f'{key}_{stage}') for stage in ('base','joint'))
        emissions[key] = dict(before=before,after=after,cut=_delta(before,after) if fields.get('disjoint') else None)
    drops = [source['cut'] for source in emissions.values()]
    combined = sum(drops) if None not in drops else None
    baseline = allowed(fields,'single_base')
    rates = [allowed(fields,key) for key in STAGES]
    remaining = baseline*prod(1-rate/100 for rate in rates) if fields.get('sequential') and None not in (baseline,*rates) else None

    days,wind,moist,matched = (fields.get(key) for key in KEYS['coverage'])
    low,high = None,None
    if days is not None and any(count is not None and count>days for count in (wind,moist,matched)):
        raise ValueError('유효일수는 같은 기간의 평가 작업일수 이하여야 합니다.')
    if matched is not None and any(count is not None and matched>count for count in (wind,moist)):
        raise ValueError('두 자료 동시 유효일은 각 자료의 유효일수 이하여야 합니다.')
    if None not in (days,wind,moist):
        low,high = max(0,wind+moist-days),min(wind,moist)
        if matched is not None and matched<low:
            raise ValueError('동시 유효일이 두 자료가 반드시 겹쳐야 하는 일수보다 적습니다.')
    applicable = matched if matched is not None else low if low==high else None
    coverage = dict(low=low,high=high,applicable=applicable,missing=_delta(days,applicable),
                    pct=applicable*100/days if None not in (days,applicable) else None)

    estimates = {}
    if fields.get('wind_scope') and not fields.get('records_only') and 'episodes' in fields:
        for side in ('base','height'):
            area,u,ut = (fields.get(f'{side}_{key}') for key in ('area','u','ut'))
            if None not in (area,u,ut):
                potential = erosion(u,ut)
                estimates[side] = dict(potential=potential,kg=fields['episodes']*area*PM10_FRACTION*potential/1000)
    wind_cut = _delta(estimates['base']['kg'],estimates['height']['kg']) if len(estimates)==2 else None
    up,down = allowed(fields,'upwind'),allowed(fields,'downwind')
    return dict(costs=costs,cost_gap=_delta(costs['mist'],costs['screen']),sources=emissions,combined=combined,
                remaining=remaining,sequence_cut=_delta(baseline,remaining),coverage=coverage,
                wind_estimates=estimates,wind_cut=wind_cut,
                excess=_delta(down,up) if fields.get('paired') and fields.get('pollutant') in POLLUTANTS else None)


def missing(fields):
    mode = fields['mode']
    if mode=='combined' and not fields.get('disjoint'):
        return ('disjoint',), '상하차 낙하와 야적 표면 풍식이 같은 기간에 중복 없이 산정됐나요? 같은 배출에 이어서 적용한 경우에는 순차 기준을 알려주세요.'
    if mode=='sequence' and not fields.get('sequential'):
        return ('sequential',), '같은 배출에서 밀폐막 다음 분무, 마지막 높이 제한을 적용한 각 단계의 잔여량 기준인가요?'
    if mode=='wind':
        if fields.get('records_only'):
            return (), ''
        if not fields.get('wind_scope'):
            return ('wind_scope',), '같은 최대풍 사건의 건조한 노출면에서 AP-42 추정으로 비교할까요?'
    keys = KEYS[mode]
    if mode=='coverage':
        if not set(keys) & fields.keys():
            return (), ''
        if fields.get('matched_days') is not None:
            keys = ('days','matched_days')
        elif {'days','wind_days','moist_days'} <= fields.keys() and max(0,fields['wind_days']+fields['moist_days']-fields['days'])==min(fields['wind_days'],fields['moist_days']):
            keys = ('days','wind_days','moist_days')
    if mode=='monitor':
        if not set(keys) & fields.keys():
            return (), ''
        if 'pollutant' not in fields:
            return ('pollutant',), '두 센서가 함께 관측한 입경이 PM10인가요, PM2.5인가요?'
    for key in keys:
        if allowed(fields,key) is None:
            label,unit = SPECS[key]
            if fields.get('records_only') and key in PROVENANCE:
                evidence = '결산' if mode=='cost' else '실측'
                return (key,), f'{label}의 현장 {evidence}값이 필요합니다. “{label} {evidence} [값]{unit}”으로 알려주세요.'
            return (key,),f'{label}을 {unit} 단위로 알려주세요.'
    if mode=='monitor' and not fields.get('paired'):
        return ('paired',),'두 값은 같은 입경·시각·평균시간에 풍향을 대조해 확인한 상풍·하풍 관측인가요?'
    return (), ''
