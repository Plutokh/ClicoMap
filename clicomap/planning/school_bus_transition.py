"""Compare replacement fleets without mixing fiscal cost and total purchase value."""

from math import isclose, isfinite


ARMS = {'lpg': 'LPG 교체안', 'ev': '전기차 교체안'}
SPECS = {
    'lpg_count': ('LPG 교체 대수', '대', 100_000), 'ev_count': ('전기차 교체 대수', '대', 100_000),
    'annual_km': ('대당 연간 주행거리', 'km/대·년', 1_000_000),
    'vacation_km': ('대당 방학 주행거리', 'km/대·년', 1_000_000),
    'term_km': ('대당 학기 중 주행거리', 'km/대·년', 1_000_000),
    'diesel': ('교체 전 경유차 NOx 계수', 'g/km', 1_000),
    'lpg': ('교체 후 LPG차 NOx 계수', 'g/km', 1_000),
    'speed': ('같은 노선의 평균차속', 'km/h', 97.3),
    'lpg_price': ('LPG 대당 구매가', '원', 10**10), 'ev_price': ('전기차 대당 구매가', '원', 10**10),
    'lpg_grant': ('LPG 대당 보조금', '원', 10**10), 'ev_grant': ('전기차 대당 보조금', '원', 10**10),
    'budget': ('공통 예산 한도', '원', 10**14),
    'manufacture_year': ('기존 차량 실제 제작연도', '년', 2100),
    'factor_year': ('기존 배출계수 실적용연식', '년', 2100),
}
LPG_NOTICE = dict(title='인천광역시 2026년 어린이 통학차량 LPG 전환 공고 제2026-584호',
                  url='https://www.incheon.go.kr/IC010307/view?curPage=135&gosigbn=A&sno=65187')
EV_NOTICE = dict(title='인천광역시 2026년 전기차 민간보급 변경 안내',url='https://www.incheon.go.kr/env/ENV060202')
EV_CEILING = dict(title='인천광역시 2026년 전기차 민간보급사업 발표',
                  url='https://www.incheon.go.kr/IC010205/view?repDt=2026-01-29&repSeq=DOM_0000000014056932')
SCHOOL = dict(title='인천광역시교육청 2026년 통학버스 운영 길라잡이와 서식',
              url='https://www.ice.go.kr/ice/na/ntt/selectNttInfo.do?mi=12313&nttSn=3389074')
CAPSS = dict(title='국가미세먼지정보센터 · 국가 대기오염물질 배출량 산정방법 편람 Ⅶ',
             url='https://capss.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49')
LPG_GRANT, LPG_PLAN, EV_PLAN, EV_LARGE_MAX = 3_000_000, 11, 14, 149_500_000
LPG_CHOICE = '인천 2026년 LPG 공고 단가 300만원을 참고로 적용'
EV_CHOICE = '인천 2026년 대형 전기통학버스 보조금 상한으로 가정'
CAPSS_DIESEL = {'medium': ('중형', '2-6', '07030301', 42.7393, -1.2949),
                'large': ('대형', '2-7', '07030401', 112.1229, -1.6393)}
CAPSS_LPG = (0.1246, -0.441)
CAPSS_CHOICE = '{size} 승합 · 경유 2015년 이후와 LPG 2006년 이후의 CAPSS 참고식 적용'
YEAR_CHOICE = '실제 차량과 계수표가 같은 실적용연식 구간임을 확인'
YEAR_GUIDANCE = ('차종·연료를 먼저 맞추고, 제작·인증 자료로 계수표의 실적용연식 구간을 고릅니다. 등록연도는 따로 확인하세요. '
                 '두 연도가 같은 표 구간에 들어가면 그 구간의 계수를 쓸 수 있습니다. 구간이 다르면 해당 차량에 맞는 계수가 필요합니다.')


def incheon(place):
    return (place or '').startswith('인천')


def _activity(fields):
    whole,term,vacation = (fields.get(key) for key in ('annual_km','term_km','vacation_km'))
    if whole is None and None not in (term,vacation):
        whole = term+vacation
    elif term is None and None not in (whole,vacation):
        term = whole-vacation
    elif vacation is None and None not in (whole,term):
        vacation = whole-term
    if any(value is not None and value<0 for value in (whole,term,vacation)) or (
        None not in (whole,term,vacation) and not isclose(whole,term+vacation,rel_tol=1e-11,abs_tol=1e-8)
    ):
        raise ValueError('같은 한 해·같은 차량의 연간 주행거리가 학기 중과 방학 주행거리의 합과 일치해야 합니다.')
    return dict(annual_km=whole, term_km=term, vacation_km=vacation)


def assess(fields):
    for key,(label,unit,maximum) in SPECS.items():
        if key not in fields:
            continue
        value = fields[key]
        minimum = 1950 if unit=='년' else 0
        if (type(value) not in (int,float) or not isfinite(value) or not minimum<=value<=maximum
                or unit in ('원','대','년') and value!=int(value)):
            raise ValueError(f'{label}은 {minimum:,}~{maximum:,} {unit} 범위에서 확인해 주세요.')
    if (fields.get('lpg_reference') or fields.get('ev_ceiling')) and not incheon(fields.get('place')):
        raise ValueError('선택한 단가는 인천의 2026년 공고입니다. 대상 지역의 보조금을 알려주세요.')
    if 'speed' in fields and fields['speed']<10:
        raise ValueError('선택 가능한 CAPSS 주행 참고식은 평균차속 10~97.3km/h 범위에서 평가합니다.')
    travel = _activity(fields)
    conflict = {'manufacture_year','factor_year'}<=fields.keys() and fields['manufacture_year']!=fields['factor_year']
    profile = CAPSS_DIESEL.get(fields.get('capss_class'))
    a_current_cohort = profile and all(fields.get(key,2015)>=2015 for key in ('manufacture_year','factor_year'))
    if profile and not a_current_cohort and 'diesel' not in fields:
        conflict = True
    elif fields.get('same_cohort') or a_current_cohort:
        conflict = False
    factors = {key:fields.get(key) for key in ('diesel','lpg')}
    computed = {}
    if profile and 'speed' in fields:
        for key,(coefficient,exponent) in (('diesel',profile[3:]),('lpg',CAPSS_LPG)):
            if factors[key] is None and (key=='lpg' or a_current_cohort):
                factors[key] = coefficient*fields['speed']**exponent
                computed[key] = dict(coefficient=coefficient,exponent=exponent)
    arms = {}
    for key in ARMS:
        count = fields.get(key+'_count')
        price = fields.get(key+'_price')
        grant_ref = LPG_GRANT if key=='lpg' and fields.get('lpg_reference') else EV_LARGE_MAX if key=='ev' and fields.get('ev_ceiling') else None
        grant = fields.get(key+'_grant',grant_ref)
        grant_basis = ('사용자 입력' if key+'_grant' in fields else '인천 2026년 LPG 공고 정액' if key=='lpg' else '인천 대형 전기차 보조금 상한 가정')
        if None not in (price,grant) and grant>price:
            raise ValueError(ARMS[key]+'의 대당 보조금이 차량 전체 구매가보다 큽니다. 같은 차량의 값을 확인해 주세요.')
        purchase = price*count if None not in (price,count) else None
        subsidy = grant*count if None not in (grant,count) else None
        out_of_pocket = purchase-subsidy if None not in (purchase,subsidy) else None
        factor = factors['lpg'] if key=='lpg' else 0
        delta = factors['diesel']-factor if None not in (factors['diesel'],factor) and not conflict else None
        effects = {part:count*km*delta/1000 if None not in (count,km,delta) else None for part,km in travel.items()}
        balance = None
        if 'budget' in fields and fields.get('budget_basis') in ('public','purchase'):
            cost = subsidy if fields['budget_basis']=='public' else purchase
            if cost is not None:
                balance = fields['budget']-cost
        arms[key] = dict(count=count, price=price, grant=grant, grant_basis=grant_basis, purchase=purchase, subsidy=subsidy,
                         out_of_pocket=out_of_pocket, delta=delta, effects=effects, balance=balance)
    return dict(travel=travel, arms=arms, year_conflict=conflict, factors=factors, computed=computed)


def next_input(fields, work):
    view = fields['view']
    if view=='year':
        if work['year_conflict']:
            return ('factor_year',), '입력한 제작연도에 맞는 계수표 구간을 확인해 주세요.', [YEAR_CHOICE] if 'diesel' in fields else []
        return (), '', []
    if missing:=tuple(key+'_count' for key in ARMS if key+'_count' not in fields):
        return missing, '두 교체안의 LPG와 전기차 대수를 알려주세요.', []
    if view=='costs':
        missing = tuple(key+'_price' for key in ARMS if work['arms'][key]['price'] is None)
        missing += tuple(key+'_grant' for key in ARMS if work['arms'][key]['grant'] is None)
        if missing:
            choices = [choice for key,choice in (('lpg_grant',LPG_CHOICE),('ev_grant',EV_CHOICE)) if key in missing] if incheon(fields.get('place')) else []
            return missing, '검토할 차량별 대당 구매가·보조금 중 아직 없는 값을 알려주세요. '+', '.join(SPECS[k][0] for k in missing)+'.', choices
    if 'budget' in fields and 'budget_basis' not in fields:
        return ('budget_basis',), '예산 한도는 공공 보조금 기준인가요, 차량 구매 총액 기준인가요?', ['공공 보조금 기준', '차량 구매 총액 기준']
    if view=='costs':
        if fields.get('wants_budget') and 'budget' not in fields:
            return ('budget',), '두 교체안에 공통으로 적용할 예산 한도를 알려주세요.', []
        return (), '', []
    if work['travel']['annual_km'] is None:
        prompt = ('학교가 제공한 기록에서 대당 연간 몇 km인지 알려주세요.' if fields.get('school_log') else
                  '학교 운행 원장의 대당 연간 주행거리를 알려주세요. 학기 중과 방학을 나눠 입력해도 됩니다.')
        return ('annual_km',), prompt, []
    if view=='vacation' and work['travel']['term_km'] is None:
        return ('vacation_km',), '같은 한 해의 대당 방학 주행거리 또는 학기 중 주행거리를 알려주세요.', []
    if work['year_conflict']:
        return ('factor_year',), '입력한 제작연도에 맞는 계수표 구간을 확인해 주세요.', [YEAR_CHOICE] if 'diesel' in fields else []
    if missing:=tuple(key for key,value in work['factors'].items() if value is None):
        if fields.get('capss_class') and 'speed' not in fields:
            return ('speed',), '선택한 CAPSS 식에 적용할 같은 노선의 평균차속을 km/h로 알려주세요.', []
        return missing, '교체 전 경유차와 교체 후 LPG차의 NOx 계수(g/km)를 알려주세요. 차량 구분을 확인한 경우 CAPSS 참고식을 선택할 수 있습니다.', [
            CAPSS_CHOICE.format(size=row[0]) for row in CAPSS_DIESEL.values()]
    if view=='compare' and fields.get('wants_budget') and 'budget' not in fields:
        return ('budget',), '같은 예산에서 비교할 공통 한도를 알려주세요. 공공 보조금이나 차량 구매 총액을 기준으로 고를 수 있습니다.', []
    if view=='compare' and 'budget_basis' in fields and 'budget' in fields:
        key = 'grant' if fields['budget_basis']=='public' else 'price'
        if missing:=tuple(f'{arm}_{key}' for arm,value in work['arms'].items() if value['balance'] is None):
            return missing,'같은 예산과 대조할 대당 금액을 알려주세요. '+', '.join(SPECS[k][0] for k in missing)+'.',[]
    return (), '', []
