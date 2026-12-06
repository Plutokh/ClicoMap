"""Ground an industrial and road-dust budget question in compatible project inputs."""

from copy import deepcopy
import re

from .conversation_state import archive_result
from .extraction_grounding import MONEY_NUM, NUM, number_value
from .policy_dates import month_ranges
from .region_intake import is_region_reply, resolve


POLICIES = {
    'industry_control': ('산업 방지시설', r'(?:산업(?:용|체)?|사업장|공장)\s*(?:대기\s*)?(?:방지시설|집진(?:기|시설))', '개소'),
    'road_dust': ('도로 먼지 저감', r'도로\s*(?:(?:(?:재)?비산\s*)?먼지\s*(?:저감|억제|관리)|(?:노면\s*)?청소차?|(?:분진\s*)?흡입차|살수)', '구간'),
}
SECTOR = re.compile('|'.join(f'(?P<{key}>{spec[1]})' for key, spec in POLICIES.items()))
AMOUNT = rf'({MONEY_NUM})\s*원'
SPECIES = r'PM\s*(?:10|2\.5)'
UNIT = r'(?:개소|시설|사업장|구간|대|곳)\s*당'
START = re.compile(r'(20\d{2})\s*(?:년\s*(\d{1,2})\s*월|-(\d{2})(?!\d))')
YEAR = re.compile(r'(?<![\d.])(\d{1,2})\s*년\s*(?:간|동안)')
GOAL = re.compile(rf'({SPECIES})(?=\s*(?:직접\s*)?(?:순)?감축량\s*(?:을|이)?\s*최대)', re.I)
CONFIRM = '입력 가정으로 조합 계산'
PUBLIC_SELECT = '국내 공개자료로 비교'
PUBLIC_CONFIRM = '공개 참고값으로 계산'
PUBLIC = re.compile(r'공개\s*(?:자료|근거|참고값)')
ROAD_FOLLOWUP = re.compile(r'(?:도로|청소차|분진흡입차).*임차.*(?:기존|보유).*추가\s*운행.*(?:비교|추가|포함|넣어)')
LOCAL_REVIEW = re.compile(r'(?:실제\s*(?:운행|운영)|남구\s*공개\s*자료|추가\s*배차).*?(?:반영|재비교|다시\s*비교)')
POLICY_FIELDS = {'capex': '단위당 설치비', 'opex': '단위당 월 운영비', 'stock': '최대 물량',
                 'lead': '설치 준비기간', 'effect': '단위당 연간 직접 감축량(kg)', 'monthly_cap': '월 설치 상한'}
EXTRA = re.compile(r'공공지원|보조금|전용\s*예산|교부|이월\s*(?:금지|불가)|중복\s*(?:배출|효과)|물질별\s*목표|'
                   r'NOx|SOx|VOC|NH3|CO2|TSP|농도|건강|버스|보일러|세탁소|공사장|항만|운행\s*제한|가동\s*조정|수명|효과\s*지연|참여율|가동률', re.I)


def _unique(values, label):
    found = set(values)
    if len(found) > 1:
        raise ValueError(f'{label}에 서로 다른 값이 있습니다. 이번 계산에 쓸 값을 하나로 알려주세요.')
    return next(iter(found), None)


def _read(draft, text, regions):
    matches = list(SECTOR.finditer(text))
    header = text[:matches[0].start()] if matches else text
    region, issue = resolve(header, regions)
    if issue:
        raise ValueError(str(issue))
    periods=list(month_ranges(header))
    if any(months<=0 or months%12 for _,months,_ in periods):
        raise ValueError('시작월과 종료월을 포함한 기간이 온전한 연 단위가 아닙니다. 기존 월 범위는 기간별 실행계획에서 그대로 검토할 수 있습니다.')
    plain=list(header)
    for _,_,(first,last) in periods:
        plain[first:last]=' '*(last-first)
    remaining=''.join(plain)
    starts=[f'{m[1]}-{int(m[2] or m[3]):02d}' for m in START.finditer(remaining)]
    start = _unique([*starts,*(start for start,_,_ in periods)], '시작 월')
    years = _unique([*(int(m[1]) for m in YEAR.finditer(remaining)),*(months//12 for _,months,_ in periods)], '평가 연수')
    budget_label=r'(?:총\s*사업비(?:\s*예산)?|(?:총\s*)?예산)'
    budget = _unique((number_value(m[1]) for m in re.finditer(budget_label+r'\s*(?:(?:은|는|을|:|한도|최대)\s*)*'+AMOUNT, header)), '예산')
    short_goal = re.fullmatch(SPECIES, text.rstrip('.?!').strip(), re.I)
    goals = [short_goal[0]] if short_goal else [match[1] for match in GOAL.finditer(text)]
    if not goals and re.search(r'최대화|가장\s*많이|우선', text):
        goals = re.findall(SPECIES, text, re.I)
    goal = _unique((re.sub(r'\s+', '', name).upper() for name in goals), '우선 물질')
    for key, value in (('region', region), ('start', start), ('years', years), ('budget', budget), ('goal', goal)):
        if value is not None:
            draft[key] = value

    patterns = {
        'capex': UNIT+r'\s*설치비\s*(?:(?:는|:|이)\s*)?'+AMOUNT,
        'opex': UNIT+r'\s*월\s*운영비\s*(?:(?:는|:|가)\s*)?'+AMOUNT,
        'stock': r'(?:최대|물량\s*상한)\s*(\d+)\s*(?:개\s*구간|개소|구간|곳|대)',
        'monthly_cap': r'월\s*(?:설치|시공)\s*상한\s*(?:(?:은|는|:|이)\s*)?(\d+)\s*(?:개\s*구간|개소|구간|곳|대)',
        'lead': r'(?:설치\s*)?준비\s*기간\s*(?:(?:은|:|이)\s*)?(\d+)\s*개월',
        'effect': UNIT+rf'\s*(?:연간|연\s+)\s*(?:직접\s*)?({SPECIES})\s*(?:순감축(?:량)?\s*)?({NUM})\s*kg',
    }
    values = {}
    for index, marker in enumerate(matches):
        clause = text[marker.end():matches[index+1].start() if index+1 < len(matches) else len(text)]
        row = values.setdefault(marker.lastgroup, {})
        for field, pattern in patterns.items():
            parsed = ((re.sub(r'\s+', '', m[1]).upper(), number_value(m[2])) if field == 'effect' else number_value(m[1])
                      for m in re.finditer(pattern, clause, re.I))
            value = _unique(parsed, POLICIES[marker.lastgroup][0]+' '+POLICY_FIELDS[field])
            if value is not None:
                if field in row and row[field] != value:
                    raise ValueError(POLICIES[marker.lastgroup][0]+'의 같은 항목에 두 값이 있습니다. 사용할 값 하나를 알려주세요.')
                row[field] = value
    for policy, row in values.items():
        draft['policies'].setdefault(policy, {}).update(row)


def _request(draft, regions):
    missing = [label for key, label in (('region', '시군구'), ('start', '시작 월'), ('years', '평가 연수'),
                                         ('budget', '총 사업비 예산'), ('goal', 'PM10 또는 PM2.5 감축량 최대화')) if key not in draft]
    if not draft.get('public_reference'):
        for policy, row in draft['policies'].items():
            fields = [label for key, label in POLICY_FIELDS.items() if key != 'monthly_cap' and key not in row]
            if fields:
                missing.append(POLICIES[policy][0]+'의 '+', '.join(fields))
    if missing:
        raise ValueError('같은 물질의 직접 감축 kg와 같은 비용 범위로 비교합니다. 다음 조건을 알려주세요. '
                         +' · '.join(missing)+'.')
    goal = draft['goal']
    n = draft['years'] * 12
    if not 1 <= n <= 120 or not 1 <= int(draft['start'][-2:]) <= 12:
        raise ValueError('시작 월과 1~10년의 평가기간을 확인해 주세요.')
    if not 0 <= draft['budget'] <= 1e12 or not draft['budget'].is_integer():
        raise ValueError('총 사업비 예산을 0~1조원의 정수 원 단위로 알려주세요.')
    base = dict(schema=1, region=draft['region'], region_name=next(row['name'] for row in regions if row['code']==draft['region']),
                start=draft['start'], months=n, mode='max_reduction', goal=goal,
                budget_krw=[int(draft['budget'])]+[0]*(n-1), carryover=True, budget_period_months=12,
                discount_rate=.045, targets=[], rules=[], observations=[], frozen_months=0,
                cost_scope='project_cost', source_limits=[])
    if draft.get('public_reference'):
        if goal != 'PM10':
            raise ValueError('이번 공개 참고값은 직접 PM10 기준입니다. PM10 감축량 최대화로 바꾸거나 직접 입력한 값으로 새 비교를 시작해 주세요.')
        if any(draft['policies'].values()):
            raise ValueError('공개값과 직접 입력한 정책 조건이 함께 있습니다. 공개값으로 비교하려면 정책별 수치를 빼고 새 질문으로 보내 주세요.')
        from clicomap.data_access.sector_public_reference import load_inputs
        from clicomap.planning.sector_public_reference import build
        from clicomap.planning.ulsan_namgu_road_reference import REGION

        region = draft['region']
        policies, evidence = build(n, region, load_inputs(local_ulsan=region == REGION))
        sources = list({source['url']: source for row in evidence['entries'] for source in row['sources']}.values())
        return dict(base, policies=policies, provenance=dict(kind='public_proxy', sources=sources, sector_reference=evidence,
                    conversation_assumptions=['예산은 시작 월에 한 번 확보하고 평가기간 중 이월합니다.',
                                              '직접 PM10 배출 감축의 사전 검토입니다. 관내 배출구·도로 현장 검증과 전체 운영비는 남아 있습니다.']))
    policies = []
    for key, row in draft['policies'].items():
        name, _, _ = POLICIES[key]
        if row['effect'][0] != goal:
            raise ValueError(f'{name}의 단위당 연간 직접 {goal} 감축량을 kg으로 알려주세요.')
        for field in ('capex', 'opex', 'stock', 'lead'):
            if row[field] < 0 or not row[field].is_integer():
                raise ValueError(f'{name}의 비용·물량·준비기간을 0 이상의 정수로 알려주세요.')
        policies.append(dict(id=key, name=name, domain='user_design', pool=key, stock=int(row['stock']),
                             capacity=[int(row.get('monthly_cap', row['stock']))]*n, participation=[1.]*n, duty=[1.]*n,
                             capex_krw=[int(row['capex'])]*n, opex_krw=[int(row['opex'])]*n,
                             orders=[None]*n, existing=[], lead_months=int(row['lead']), lag_months=0,
                             ramp_months=0., life_months=n, decay_annual=0., seasonal_weights=[1/12]*12,
                             effects_annual_kg={'declared': {goal: row['effect'][1]}},
                             effect_basis='사용자 입력 시나리오 · 단위당 연간 직접 감축 · 월별 균등 가정',
                             cost_basis='사용자 입력 시나리오 · 단위당 설치비와 가동월 운영비'))
    return dict(base, policies=policies, provenance={'kind':'user_declared','sources':[],
                'conversation_assumptions':['서로 독립된 산업 배출원과 도로 비산먼지 구간을 가정합니다.',
                '예산은 시작 월에 한 번 확보하고 평가기간 중 이월합니다. 월 설치 상한이 미입력이면 총 물량을 월 한도로 사용합니다.',
                '준비 완료 후 가동률 100%, 계절 균등, 평가기간 동안 수명 유지와 성능 저하 0을 가정합니다.']})


def try_respond(previous, text, resources):
    from clicomap.planning.ulsan_namgu_road_reference import REGION

    old = previous or {}
    active = old.get('route') == 'sector_pathway_setup' and not re.search(r'새\s*질문|처음부터', text)
    sectors = {match.lastgroup for match in SECTOR.finditer(text)}
    explicit = sectors == set(POLICIES) and bool(re.search(r'예산|사업비', text)) and bool(re.search(r'조합|함께|같이|배분|비교|최대화', text))
    confirm = active and text in (CONFIRM, PUBLIC_CONFIRM)
    saved = (old.get('result') or {}).get('document', {}).get('request', {})
    previous_reference = saved.get('provenance', {}).get('sector_reference', {})
    add_operations = previous_reference.get('version') == 1 and ROAD_FOLLOWUP.search(text) and not re.search(r'예산|\d|기간', text)
    local_refresh = (saved.get('region') == REGION and previous_reference.get('version') in (1, 2)
                     and (text == PUBLIC_SELECT or LOCAL_REVIEW.search(text)) and not re.search(r'예산|\d|기간', text))
    public = bool(PUBLIC.search(text) or add_operations or local_refresh)
    reuse = ((text == PUBLIC_SELECT or add_operations or local_refresh) and saved.get('schema') == 1 and saved.get('goal') == 'PM10'
             and saved.get('mode') == 'max_reduction' and saved.get('cost_scope') == 'project_cost'
             and ({policy['id'] for policy in saved['policies']} == set(POLICIES) or add_operations or local_refresh)
             and saved['months'] % 12 == 0 and not any(saved['budget_krw'][1:])
             and not any(saved[key] for key in ('rules', 'targets', 'observations', 'source_limits', 'frozen_months')))
    regions = resources.get('regions', ())
    region, _ = resolve(text, regions) if active and not sectors else (None, None)
    if not (explicit or reuse or active and (confirm or public or sectors or region and is_region_reply(text, region, regions)
                                    or re.search(r'예산|PM\s*(?:10|2\.5)|20\d{2}\s*년', text, re.I))):
        return None
    from .conversation import new_state
    from .pathway_conversation import calculate

    state = deepcopy(previous or new_state())
    archive_result(state)
    draft = deepcopy(state['fields'].get('sector_draft')) if active else {'policies': {key: {} for key in POLICIES}}
    if reuse:
        draft.update(region=saved['region'], start=saved['start'], years=saved['months']//12,
                     budget=float(saved['budget_krw'][0]), goal=saved['goal'])
    question = (state['question']+'\n'+text if active or reuse else text)[-4000:]
    state.update(route='sector_pathway_setup', fields={'sector_draft': draft}, revision=state['revision']+1,
                 result=None, question=question)
    choices = []
    try:
        if not confirm:
            if EXTRA.search(text) or re.search(r'(?:원|kg|개월)\s*(?:~|에서|이상|이하)', text):
                draft['extra_constraints'] = '사업비·직접 감축 외에 별도 조건이 있습니다. 기간별 실행계획에서 해당 조건을 검토하거나, “새 질문”으로 단일 물질과 총 사업비 조건의 시나리오를 입력해 주세요.'
            if draft.get('extra_constraints'):
                raise ValueError(draft['extra_constraints'])
            updated = deepcopy(draft)
            _read(updated, text, regions)
            if public:
                updated['public_reference'] = True
            state['fields']['sector_draft'] = draft = updated
        if draft.get('extra_constraints'):
            raise ValueError(draft['extra_constraints'])
        request = _request(draft, regions)
        from clicomap.planning.pathway_service import validate_request

        validate_request(request)
        button = PUBLIC_CONFIRM if draft.get('public_reference') else CONFIRM
        if confirm and text == button and button in (old.get('clarification') or {}).get('choices', []):
            calculated = calculate(state, request)
            calculated['messages'][-2]['content'] = text
            return calculated
        header = f"{request['region_name']} · {request['start']}부터 {draft['years']}년 · 총 사업비 {int(draft['budget']):,}원 · 직접 {request['goal']} 순감축 최대화"
        if draft.get('public_reference'):
            from clicomap.planning.sector_public_reference import screened_candidate

            industry = request['policies'][0]
            road = screened_candidate(request)
            reference = request['provenance']['sector_reference']
            operations = reference['road_operations']['candidates']
            prompt = (header+f"\n\n- 산업 여과집진 · 공개 평균 설치비 **{industry['capex_krw'][0]:,}원/개소**. "
                      f"여과포 교체비 **{industry['opex_krw'][0]:,}원/가동월**과 타 업종 PM10 입경비를 적용합니다."
                      f"\n- 신규 차량 구매 · 공개 구매비 **{road['capex_krw']:,}원**. {road['reason']}.")
            if reference.get('local_review'):
                prompt += ("\n- 기존 차량 추가 운행과 1일 임차 · 남구의 추가 배차 일수와 단축 계약 단가가 확인되면 적용할 수 있습니다. "
                           "배차·임차가 가능하다고 놓은 비교와 서울 중구 계약의 비용 참고안은 모형 구현 탭에서 확인할 수 있습니다.")
            else:
                prompt += (f"\n- 분진흡입차 임차 · **{operations['road_rental']['day_krw']:,}원/일**. 울산항 실제 계약을 일 단가로 환산하며 단축 계약도 같은 단가를 가정합니다."
                           f"\n- 기존 차량 추가 운행 · **{operations['road_extra']['day_krw']:,}원/일**. 국내 유류·정비 예산과 운전원 보수를 대용합니다."
                           "\n\n도로 효과는 추가 청소거리로 환산한 시나리오입니다. 관내 배차 여유와 현장 PM10 실측은 확인이 필요합니다.")
        else:
            rows = [f"- {p['name']} · 최대 {p['stock']}{POLICIES[p['id']][2]}, 월 상한 {p['capacity'][0]} · 설치 {p['capex_krw'][0]:,}원, 월 운영 {p['opex_krw'][0]:,}원 · 단위당 연 {p['effects_annual_kg']['declared'][request['goal']]:,g}kg · 준비 {p['lead_months']}개월" for p in request['policies']]
            prompt = (header+'\n\n'+'\n'.join(rows)+'\n\n비용·감축량은 입력한 시나리오 가정입니다. 두 배출원은 독립으로 두고, 예산은 시작 월에 확보합니다. 준비 완료 후 월별 효과와 운영비를 계산하며 가동률 100%, 계절 균등, 평가기간 중 수명 유지와 성능 저하 0을 적용합니다.')
        choices = [button]
    except (ValueError, StopIteration) as error:
        prompt = str(error) or '대상 시군구를 다시 확인해 주세요.'
        if (not draft.get('public_reference') and not draft.get('extra_constraints') and not any(draft['policies'].values())
                and draft.get('goal') == 'PM10' and all(key in draft for key in ('region', 'start', 'years', 'budget'))):
            prompt += '\n\n관내 단가·감축량이 없으면 국내 설치·계약 자료와 공개 계수로 비교할 수 있습니다.'
            choices = [PUBLIC_SELECT]
    state['clarification'] = dict(prompt=prompt, choices=choices, reason='사업비와 직접 배출 순감축량의 입력 범위를 확인합니다.')
    state['messages'] = [*state['messages'], dict(role='user', content=text), dict(role='assistant', content=prompt)][-40:]
    return state
