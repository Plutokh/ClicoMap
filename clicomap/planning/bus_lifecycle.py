"""Compare cohort retirement, direct PM10 and actual cash inputs for bus alternatives."""

from math import isclose, isfinite


ARMS = {'replace':'교체안', 'dpf':'장치안'}
SPECS = {
    'replace_count':('교체 대수','대',100_000), 'dpf_count':('장치 부착 대수','대',100_000),
    'early_count':('먼저 폐차할 장치 차량 대수','대',100_000),
    'horizon':('공통 평가 기간','개월',360), 'replace_months':('교체안의 감축 대상 운행 기간','개월',600),
    'dpf_months':('장치 차량의 기본 예정 운행 기간','개월',600),
    'early_months':('먼저 폐차할 장치 차량의 예정 잔존운행','개월',600),
    'advance':('폐차를 앞당기는 기간','개월',600), 'life':('장치 설치비 배분 기간','개월',600),
    'replace_rate':('교체 대당 연간 PM10 감축','kg/대·년',10_000), 'dpf_rate':('장치 대당 연간 PM10 감축','kg/대·년',10_000),
    'replace_km':('교체 차량 대당 연간 주행거리','km/대·년',1_000_000),
    'dpf_km':('장치 차량 대당 연간 주행거리','km/대·년',1_000_000),
    'old_replace':('교체 전 차량 PM10 계수','g/km',1_000), 'new_replace':('교체 후 차량 PM10 계수','g/km',1_000),
    'old_dpf':('장치 부착 전 차량 PM10 계수','g/km',1_000), 'dpf_eff':('장치 실도로 PM10 저감률','%',100),
    'speed':('기존 차량군의 평균차속','km/h',80),
    'replace_install':('교체 대당 구매가','원',10**10), 'dpf_install':('장치 대당 설치비','원',10**10),
    'replace_maint':('교체 대당 연간 정비비','원/대·년',10**10), 'dpf_maint':('장치 대당 연간 정비비','원/대·년',10**10),
    'grant_received':('장치 대당 실제 지급 보조금','원',10**10),
}
NOTICE = dict(title='순천시 2026년 DPF 부착 지원 공고 제2026-739호',
              url='https://www.suncheon.go.kr/kr/news/0004/0005/0001/?mode=view&seq=61301')
BUDGET = dict(title='순천시 2026년도 제1회 추경 예산서 · 기후에너지과',
              url='https://m.suncheon.go.kr/kr/down/news/news_2026_1/t43.pdf')
CERTIFICATION = dict(title='국립환경과학원 · 운행자동차 배출가스저감장치·저공해엔진 인증방법 및 절차',
                     url='https://www.law.go.kr/LSW/admRulLsInfoP.do?admRulSeq=2100000267126')
ROAD_MEASUREMENT = dict(title='국립환경과학원 · 운행차 배출가스 저감장치 성능 관리 개선 연구 Ⅱ',
                        url='https://dl.nanet.go.kr/detail/MONO1201948870')
CAPSS = dict(title='대기오염물질 배출량 편람 Ⅶ · 표 2-7과 PM10 분율 주석',
             url='https://capss.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49')
CAPSS_ROWS = {
    '2008':('2008년~2010년 9월',0.2418,-0.4727),
    '2010':('2010년 10월~2014년',0.2125,-0.4650),
    '2015':('2015년 이후',0.0363,-0.4727),
}
CAPSS_CHOICE = '두 안의 기존 차량에 CAPSS 시내 경유버스 {} 구간 적용'
ELECTRIC = '교체 후 차량을 전기버스로 가정'
OPERATE_TO_END = '교체안과 장치안의 나머지 차량은 평가 종료까지 운행'
ADVANCE_ALL = '장치 부착 차량 전체의 폐차 시기를 앞당김'
ADVANCE_EARLY = '먼저 폐차할 장치 차량만 일정을 앞당김'
GRANT_TERMS = '순천시 공고의 보조금 회수 기준 적용'
PLAN_COUNT, PER_BUDGET = 2, 3_300_000
GRANT_RATES = (70,65,60,55,50,40,30,20)


def suncheon(place):
    return str(place or '').rstrip().endswith('순천시')


def _validate(fields):
    for key,(label,unit,maximum) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        minimum = -maximum if key=='replace_rate' else 10 if key=='speed' else 1 if key in ('horizon','life','dpf_count','replace_count') else 0
        if (type(value) not in (int,float) or not isfinite(value) or not minimum<=value<=maximum
                or (unit in ('대','개월','원','원/대·년') and int(value)!=value)):
            raise ValueError(f'{label}은 {minimum:,}~{maximum:,} {unit} 범위에서 확인해 주세요.')
    if {'early_count','dpf_count'}<=fields.keys() and fields['early_count']>fields['dpf_count']:
        raise ValueError('먼저 폐차하는 대수는 장치 부착 대수 이하여야 합니다.')
    if {'early_months','dpf_months'}<=fields.keys() and fields.get('early_count',0)>0 and fields['early_months']>fields['dpf_months']:
        raise ValueError('먼저 폐차할 차량의 잔여 기간은 나머지보다 길 수 없습니다.')
    if fields.get('advance_scope')=='early' and not fields.get('early_count'):
        raise ValueError('먼저 폐차할 장치 차량의 대수를 알려주세요.')
    if fields.get('grant_terms') and not suncheon(fields.get('place')):
        raise ValueError('순천시 공고 회수율을 적용할 때는 대상 지역을 순천시로 확인해 주세요.')


def _rates(fields, factors):
    rates = {key:fields.get(key+'_rate') for key in ARMS}
    if rates['replace'] is None and 'replace_km' in fields and None not in (factors['old_replace'],factors['new_replace']):
        rates['replace'] = fields['replace_km']*(factors['old_replace']-factors['new_replace'])/1000
    if rates['dpf'] is None and {'dpf_km','dpf_eff'}<=fields.keys() and factors['old_dpf'] is not None:
        rates['dpf'] = fields['dpf_km']*factors['old_dpf']*fields['dpf_eff']/100/1000
    return rates


def _cohorts(fields):
    horizon = fields.get('horizon')
    default = horizon if fields.get('operate_to_end') else None
    replaced = fields.get('replace_count')
    retrofitted = fields.get('dpf_count')
    early = fields.get('early_count',0)
    groups = {'replace':[[replaced,fields.get('replace_months',default)]] if replaced is not None else [], 'dpf':[]}
    if retrofitted is not None and retrofitted>early:
        groups['dpf'].append([retrofitted-early,fields.get('dpf_months',default)])
    if early and retrofitted is not None:
        groups['dpf'].append([early,fields.get('early_months')])
    scope = fields.get('advance_scope') or ('all' if not early else None)
    current = {key:list(rows) for key,rows in groups.items()}
    if scope and 'advance' in fields:
        current['dpf'] = [[count, max(0,stop-fields['advance']) if stop is not None and (scope=='all' or idx==len(groups['dpf'])-1) else stop]
                          for idx,(count,stop) in enumerate(groups['dpf'])]
    return groups,current,scope


def crossing_points(monthly):
    """Find leadership changes in cumulative reduction, excluding initial equality."""
    changes = []
    previous = tied_from = None
    for row in monthly:
        month = row['month']
        difference = row['dpf_pm']-row['replace_pm']
        if isclose(difference,0,abs_tol=1e-9):
            if previous and tied_from is None:
                tied_from = month
            continue
        if previous and (difference>0)!=(previous[1]>0):
            first_month,first_diff = previous
            crossing = first_month+(month-first_month)*abs(first_diff)/(abs(first_diff)+abs(difference)) if tied_from is None else tied_from
            changes.append(dict(month=crossing, through=month-1 if tied_from is not None else crossing,
                                leader='dpf' if difference>0 else 'replace', segment=[first_month,first_diff,month,difference]))
        previous,tied_from = (month,difference),None
    return changes


def assess(fields):
    _validate(fields)
    horizon = fields.get('horizon')
    capss = CAPSS_ROWS.get(fields.get('capss_class'))
    reference_factor = capss[1]*fields['speed']**capss[2] if capss and 'speed' in fields else None
    factors = {key:fields.get(key,reference_factor) for key in ('old_replace','old_dpf')}
    factors['new_replace'] = fields.get('new_replace',0 if fields.get('electric') else None)
    rates = _rates(fields,factors)
    planned,groups,scope = _cohorts(fields)
    unresolved_shift = 'advance' in fields and scope is None
    arms = {}
    for key in ARMS:
        count = fields.get(key+'_count')
        stops = groups[key]
        timing_known = stops and all(length is not None for _,length in stops) and not (key=='dpf' and unresolved_shift)
        vehicle_months = sum(count*min(length,horizon) for count,length in stops) if timing_known and horizon is not None else None
        capital = fields.get(key+'_install')
        maintenance = fields.get(key+'_maint')
        arms[key] = dict(count=count,months=vehicle_months,
            direct=vehicle_months*rates[key]/12 if None not in (vehicle_months,rates[key]) else None,
            capital=count*capital if None not in (count,capital) else None,
            maintenance=vehicle_months*maintenance/12 if None not in (vehicle_months,maintenance) else None)
    monthly = []
    if all(arm['direct'] is not None for arm in arms.values()):
        for month in range(int(horizon)+1):
            monthly.append(dict(month=month,**{key+'_pm':sum(count*min(stop,month) for count,stop in groups[key])*rates[key]/12
                                              for key in ARMS}))
    book = None
    if {'life','dpf_install'}<=fields.keys() and groups['dpf'] and all(stop is not None for _,stop in groups['dpf']) and not unresolved_shift:
        life,capital = fields['life'],fields['dpf_install']

        def remaining(stops):
            return sum(count*capital*max(0,life-length)/life for count,length in stops)

        book = dict(before=remaining(planned['dpf']), after=remaining(groups['dpf']))
        book['difference'] = book['after']-book['before']
    grant = None
    if fields.get('grant_terms') and 'grant_received' in fields and groups['dpf'] and not unresolved_shift and all(stop is not None for _,stop in groups['dpf']):
        rows = [[count,stop,GRANT_RATES[int(stop)//3] if stop<24 else 0] for count,stop in groups['dpf']]
        grant = dict(rows=rows,amount=sum(count*fields['grant_received']*rate/100 for count,_,rate in rows))
    return dict(arms=arms,rates=rates,factors=factors,reference_factor=reference_factor,groups=groups,planned=planned,scope=scope,book=book,
                monthly=monthly,switches=crossing_points(monthly),grant=grant)


def _missing_stops(fields,arms):
    early, count = fields.get('early_count',0), fields.get('dpf_count',0)
    to_end = fields.get('operate_to_end') and 'horizon' in fields
    keys = []
    if 'dpf' in arms and early and 'early_months' not in fields:
        keys.append('early_months')
    if not to_end:
        if 'replace' in arms and 'replace_months' not in fields:
            keys.append('replace_months')
        if 'dpf' in arms and count>early and 'dpf_months' not in fields:
            keys.append('dpf_months')
    return tuple(keys)


def next_input(fields,work):
    view = fields['view']
    if view=='evidence':
        return (), '', []
    if view=='retirement':
        if missing:=tuple(key for key in ('dpf_count','advance') if key not in fields):
            return missing,'장치 부착 대수와 폐차를 몇 년 또는 몇 개월 앞당기는지 알려주세요.',[]
        if work['scope'] is None:
            return ('advance_scope',),'폐차를 앞당기는 차량이 장치안 전체인가요, 먼저 폐차할 차량만인가요?',[ADVANCE_ALL,ADVANCE_EARLY]
        if keys:=_missing_stops(fields,('dpf',)):
            return keys,'장치를 붙인 시점부터 원래 몇 년 또는 몇 개월 운행할 예정이었나요?',[]
        if fields.get('grant_terms') and 'grant_received' not in fields:
            return ('grant_received',),'해당 차량 한 대에 실제 지급된 보조금은 얼마인가요?',[]
        if missing:=tuple(key for key in ('dpf_install','life') if key not in fields):
            return missing,'폐차 시점의 장부 미상각액 계산에 필요한 장치 대당 설치비와 비용 배분 기간을 알려주세요.',[]
        return (), '', []
    if missing:=tuple(key for key in ('replace_count','dpf_count','horizon') if key not in fields):
        return missing,'비교할 교체·장치 대수와 공통 평가 기간을 알려주세요.',[]
    if 'advance' in fields and work['scope'] is None:
        return ('advance_scope',),'폐차를 앞당기는 차량의 범위를 골라주세요.',[ADVANCE_ALL,ADVANCE_EARLY]
    if keys:=_missing_stops(fields,ARMS):
        if 'early_months' in keys:
            return ('early_months',),'먼저 폐차할 차량은 몇 년 또는 몇 개월 운행하나요?',[]
        prompt = '각 안에서 감축 대상 차량이 몇 년 운행하나요? 평가 종료까지 운행한다면 그 조건을 선택할 수 있습니다.'
        if fields.get('early_count'):
            prompt = f"먼저 폐차할 {fields['early_count']}대의 {fields['early_months']}개월을 반영했습니다. 나머지 차량은 몇 년 운행하나요? 평가 종료까지 운행한다면 그 조건을 선택할 수 있습니다."
        return keys,prompt,[OPERATE_TO_END]
    if missing:=tuple(key+'_rate' for key,rate in work['rates'].items() if rate is None):
        if fields.get('capss_class') and 'speed' not in fields:
            return ('speed',),'두 비교안의 기존 차량에 적용할 같은 노선의 평균차속을 알려주세요. 10~80 km/h의 참고식으로 계산합니다.',[]
        if fields.get('capss_class') or fields.get('electric'):
            keys = []
            for key in missing:
                arm = key.split('_')[0]
                if arm+'_km' not in fields:
                    keys.append(arm+'_km')
                if work['factors']['old_'+arm] is None:
                    keys.append('old_'+arm)
                if arm=='replace' and work['factors']['new_replace'] is None:
                    keys.append('new_replace')
                if arm=='dpf' and 'dpf_eff' not in fields:
                    keys.append('dpf_eff')
            labels = ', '.join(SPECS[key][0] for key in keys)
            return tuple(keys),f'확인할 항목은 {labels}입니다. 대당 연간 PM10 감축량이 있으면 바로 입력할 수 있습니다.',[ELECTRIC] if 'new_replace' in keys else []
        return missing,'교체와 장치의 대당 연간 PM10 감축량을 kg으로 알려주세요. 주행거리와 차종별 계수·장치 저감률로도 계산할 수 있습니다.',[
            CAPSS_CHOICE.format(row[0]) for row in CAPSS_ROWS.values()]
    if view=='compare' and (missing:=tuple(key for key in ('replace_maint','dpf_maint') if key not in fields)):
        return missing,'정비비 비교에 사용할 교체안과 장치안의 대당 연간 정비비를 알려주세요.',[]
    return (), '', []
