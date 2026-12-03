"""Allocate a common forklift budget, preserving the bounds of pooled activity data."""

from math import isfinite

from .cargo_equipment import SPECIES


MINISTRY = dict(title='기후에너지환경부 · 2톤급 지게차 전동화 개조 규격별 장치가격·보조금',
                url='https://www.mcee.go.kr/mamo/web/index.do?menuId=16244')
PEMS = dict(title='국가미세먼지정보센터 · 무·반·전부하 지게차 실도로 시험',
            url='https://www.air.go.kr/article/view.do?articleId=556&boardId=21&currentPageNo=1&menuId=214')
OSH = dict(title='산업안전보건연구원 · 디젤엔진배출물 노출실태와 작업환경관리',
           url='https://oshri.kosha.or.kr/oshri/publication/researchReportSearch.do?articleNo=419730&attachNo=237034&mode=download')
NOTICE = dict(title='창원시 공고 제2026-374호 · 노후 건설기계 저공해조치',
              url='https://www.changwon.go.kr/cwportal/10310/10438/10439.web?amode=view&cpage=1&not_ancmt_mgt_no=203826&section=gosi')
CAPSS = dict(title='국가 대기오염물질 배출량 산정편람 Ⅶ · 건설장비, 표 8-38·8-39',
             url='https://capss.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49')
PUBLIC_COST = 34_148_000
CHANGWON_PLAN = 9
CAPSS_LOAD = 48
LOAD_CHOICE = 'CAPSS 건설장비 대표 엔진 부하율 48% 적용'
TIER_CHOICES = {tier:f'CAPSS 지게차 {tier} 확인 후 NOx 축일 계수 적용' for tier in ('Tier-1','Tier-2','Tier-3','Tier-4')}
NOX_FACTORS = {
    'Tier-1': ((19,37,9.70),(37,75,9.70),(75,130,9.70),(130,560,9.70)),
    'Tier-2': ((19,37,6.27),(37,75,6.27),(75,130,5.52),(130,560,5.55)),
    'Tier-3': ((19,37,5.13),(37,75,3.69),(75,130,3.66),(130,560,3.58)),
    'Tier-4': ((0,8,5.230),(8,19,5.370),(19,37,3.374),(37,56,3.501),(56,130,0.188),(130,560,0.191)),
}
PUBLIC_CHOICE = '두 구역에 2톤급 리튬이온 지게차 전동화 장치가격 참고값 적용'
FUEL_SCOPE = '부서 연료 총량은 비교 대상 경유 지게차에만 사용'
UNIFORM = '같은 구역 안에서 장비 한 대당 연료 사용량이 같다고 가정'
UNCHANGED = '같은 장비와 부하에서 가동시간만 변경'
WELL_MIXED = '같은 환기 조건에서 작업장 완전혼합 정상상태로 비교'
ZONES = {'indoor':'실내','outdoor':'야외'}
ARMS = {'indoor':'실내 한정안','outdoor':'야외 우선안'}
SPECS = {
    'fleet':('비교할 경유 지게차 전체','대',100_000),'indoor':('실내 지게차','대',100_000),'outdoor':('야외 지게차','대',100_000),
    'budget':('두 안의 공통 개조 예산','원',10**13),'indoor_cost':('실내 대당 개조비','원',10**10),'outdoor_cost':('야외 대당 개조비','원',10**10),
    'fuel':('부서 연간 경유 사용량','L/년',10**10),'indoor_share':('실내 지게차 연료 비중','%',100),
    'fuel_factor':('경유 사용량 배출계수','g/L',100_000),
    'before_h':('변경 전 대당 하루 가동','시간',24),'after_h':('변경 후 대당 하루 가동','시간',24),
    'affected':('가동시간이 바뀐 교체 장비','대',100_000),'days':('연간 가동일','일',366),
    'rated':('기존 엔진 대당 정격출력','kW',2000),'load':('평균 엔진 부하율','%',100),
    'average':('실측 평균 엔진 축출력','kW',2000),'shaft_factor':('엔진 축일 배출계수','g/kWh축',100_000),
    'room_rate':('실내 발생 감소량','g/h',100_000),'room_volume':('작업장 체적','m³',10**8),'ach':('시간당 실외공기 교환율','회/h',150),
    'indoor_mass':('실내 연간 발생 감축량','kg/년',10**8),'outdoor_mass':('야외 연간 직접 감축량','kg/년',10**8),
    'release':('실내 발생의 연간 유출률','%',100),
}


def _validate(fields):
    for key,(label,unit,limit) in SPECS.items():
        if key not in fields:
            continue
        val = fields[key]
        positive = key in ('indoor_cost','outdoor_cost','room_volume','ach')
        if (type(val) not in (int,float) or not isfinite(val) or not 0<=val<=limit or positive and val==0
                or unit in ('대','원','일') and int(val)!=val):
            raise ValueError(f'{label}의 값과 단위를 확인해 주세요.')
    if fields.get('species') not in (None,*SPECIES):
        raise ValueError('배출 물질을 확인해 주세요.')
    if fields.get('tier') not in (None,*NOX_FACTORS):
        raise ValueError('지게차 엔진의 CAPSS 규제 단계를 확인해 주세요.')
    if 'average' in fields and 'rated' in fields and fields['average']>fields['rated']:
        raise ValueError('평균 엔진 축출력이 같은 엔진의 정격출력보다 큽니다. 엔진과 계측 단위를 확인해 주세요.')
    if fields.get('fleet') is not None and fields.get('affected',0)>fields['fleet']:
        raise ValueError('교체 대상 대수는 보유 대수 이하입니다.')


def _range(total,indoor_range,picks,counts,uniform):
    ratios = {}
    for key in ZONES:
        chosen,n = picks[key],counts[key]
        ratios[key] = (0,0) if not chosen else (1,1) if chosen==n else (chosen/n,chosen/n) if uniform else (0,1)
    endpoints = []
    for index,extreme in ((0,min),(1,max)):
        i,o = ratios['indoor'][index],ratios['outdoor'][index]
        amount, allocation = extreme((x*i+(total-x)*o,x) for x in indoor_range)
        endpoints.append(dict(litres=amount,indoor=allocation,outdoor=total-allocation,ratios=[i,o]))
    return endpoints


def _portfolio(fields):
    counts = {key:fields.get(key) for key in ZONES}
    total = fields.get('fleet')
    declared = [value for value in counts.values() if value is not None]
    if total is not None:
        if sum(declared)>total or len(declared)==2 and sum(declared)!=total:
            raise ValueError('실내와 야외 장비는 중복 없이 전체 경유 지게차 대수와 맞아야 합니다.')
        if len(declared)==1:
            counts = {key:total-declared[0] if value is None else value for key,value in counts.items()}
    costs = {key:fields.get(key+'_cost',PUBLIC_COST if fields.get('public_cost') else None) for key in ZONES}
    arms = {}
    fuel = fields.get('fuel') if fields.get('fuel_only') else None
    if None not in (*counts.values(),*costs.values(),fields.get('budget')):
        cap = fields['budget']
        for arm,order in (('indoor',('indoor',)),('outdoor',('outdoor','indoor'))):
            remaining = cap
            picks = dict.fromkeys(ZONES,0)
            for key in order:
                picks[key] = min(counts[key],remaining//costs[key])
                remaining -= picks[key]*costs[key]
            litres = endpoints = None
            if fuel is not None:
                share = fields.get('indoor_share')
                if not sum(counts.values()) and fuel:
                    raise ValueError('지게차가 없는 차량군에는 전용 연료 사용량을 배분할 수 없습니다.')
                if (not counts['indoor'] and (share or 0)>0 or not counts['outdoor'] and share is not None and share<100) and fuel:
                    raise ValueError('대수가 없는 구역에 연료 사용량이 배분되었습니다.')
                low,high = ([fuel*share/100]*2 if share is not None else [0,0] if not counts['indoor'] else [fuel,fuel]
                            if not counts['outdoor'] else [0,fuel])
                endpoints = _range(fuel,(low,high),picks,counts,fields.get('uniform'))
                litres = [row['litres'] for row in endpoints]
            kg = [x*fields['fuel_factor']/1000 for x in litres] if litres is not None and 'fuel_factor' in fields and fields.get('species') else None
            arms[arm] = dict(picks=picks,used=cap-remaining,left=remaining,fuel=litres,kg=kg,endpoints=endpoints)
    return dict(counts=counts,costs=costs,arms=arms)


def _activity(fields):
    load = fields.get('load',CAPSS_LOAD if fields.get('capss_load') else None)
    proxy = fields['rated']*load/100 if 'rated' in fields and load is not None else None
    power = fields.get('average',proxy)
    energy = {key:None for key in ('before','after')}
    factor = fields.get('shaft_factor') if fields.get('species') else None
    reference = None
    if factor is None and fields.get('species')=='NOx' and fields.get('tier') and 'rated' in fields:
        reference = next((list(row) for row in NOX_FACTORS[fields['tier']] if row[0]<=fields['rated']<row[1]),None)
        if reference is None:
            raise ValueError('정격출력이 선택한 CAPSS Tier의 표에 있는 범위 밖입니다. 적용할 축일 계수를 직접 알려주세요.')
        factor = reference[2]
    ratio = None
    if fields.get('same_duty') and fields.get('before_h'):
        if 'after_h' in fields:
            ratio = fields['after_h']/fields['before_h']
    if fields.get('same_duty') and None not in (power,fields.get('affected'),fields.get('days')):
        for key in energy:
            if key+'_h' in fields:
                energy[key] = power*fields[key+'_h']*fields['affected']*fields['days']
    direct = {key:val*factor/1000 if None not in (val,factor) else None for key,val in energy.items()}
    return dict(power=power,proxy=proxy,load=load,energy=energy,direct=direct,ratio=ratio,factor=factor,reference=reference)


def _boundaries(fields):
    flow = fields['room_volume']*fields['ach'] if {'room_volume','ach'}<=fields.keys() else None
    concentration = (fields['room_rate']*1_000_000/flow if flow and fields.get('same_room') and 'room_rate' in fields and fields.get('species') else None)
    exported = (fields['indoor_mass']*fields['release']/100 if {'indoor_mass','release'}<=fields.keys() and fields.get('species') else None)
    city = exported+fields['outdoor_mass'] if exported is not None and 'outdoor_mass' in fields else None
    return dict(flow=flow,concentration=concentration,exported=exported,city=city)


def assess(fields):
    _validate(fields)
    return dict(portfolio=_portfolio(fields),activity=_activity(fields),boundaries=_boundaries(fields))


def next_input(fields,work):
    view = fields['view']
    if view=='portfolio':
        portfolio = work['portfolio']
        if any(value is None for value in portfolio['counts'].values()):
            return ('indoor','outdoor'),'실내와 야외에 배정된 대수를 확인해 주세요. 전체 대수가 있으면 한쪽 대수로 나머지를 구합니다.',[]
        keys = (('budget',) if 'budget' not in fields else ())+tuple(key+'_cost' for key,val in portfolio['costs'].items() if val is None)
        if keys:
            return keys,'계산할 공통 예산과 구역별 대당 개조비를 알려주세요.',[PUBLIC_CHOICE]
        if any(arm['picks']['indoor'] or arm['picks']['outdoor'] for arm in portfolio['arms'].values()):
            if not fields.get('fuel_only'):
                return ('fuel_only',),'부서 총량이 비교 대상 경유 지게차만의 연료인가요? 다른 장비도 쓰면 지게차에 해당하는 사용량을 먼저 구분해 주세요.',[FUEL_SCOPE]
            if missing:=tuple(key for key in ('fuel','species','fuel_factor') if key not in fields):
                return missing,'직접 감축 범위를 계산할 지게차 연료 총량과 물질별 연료 배출계수를 알려주세요.',[]
        return (), '', []
    if view in ('hours','power'):
        if view=='hours':
            if missing:=tuple(key for key in ('before_h','after_h') if key not in fields):
                return missing,'변경 전후의 대당 하루 가동시간을 알려주세요.',[]
            if not fields.get('same_duty'):
                return ('same_duty',),'장비·평균 부하와 연간 가동일은 그대로이고 하루 가동시간만 바뀌나요?',[UNCHANGED]
        activity = work['activity']
        if activity['power'] is None:
            keys = tuple(key for key in ('rated','load') if key not in fields and (key!='load' or activity['load'] is None))
            return keys,'실측 평균 엔진 축출력 또는 정격출력과 엔진 부하율을 알려주세요. 인양 하중의 비율은 별도입니다.',[LOAD_CHOICE] if 'load' in keys else []
        if view=='hours':
            keys = tuple(key for key in ('affected','days','species') if key not in fields)
            if activity['factor'] is None:
                keys += ('rated',) if fields.get('tier') and 'rated' not in fields and fields.get('species')=='NOx' else ('shaft_factor',)
            labels = ', '.join(SPECS[key][0] if key in SPECS else '대상 물질' for key in keys)
            if keys:
                return keys,f'연간 감축량 계산에 필요한 값은 {labels}입니다.',list(TIER_CHOICES.values()) if 'shaft_factor' in keys and fields.get('species') in (None,'NOx') else []
        return (), '', []
    missing = tuple(k for k in ('species','room_rate','room_volume','ach','indoor_mass','outdoor_mass','release') if k not in fields)
    if missing:
        return missing,'작업장 농도는 시간당 실내 발생량과 환기로, 도시 직접배출은 연간 야외량과 실내에서 밖으로 나가는 양으로 계산합니다.',[WELL_MIXED]
    if not fields.get('same_room'):
        return ('same_room',),'같은 환기 조건의 작업장을 완전혼합 정상상태로 비교할까요?',[WELL_MIXED]
    return (), '', []
