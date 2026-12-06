"""Explicit execution quantities and intent; no invented reduction percentages."""
import re
from .extraction_grounding import (
    ALIASES, BUS_QUANTITY_SUBJECT, NUM, maximizes_reduction_effect, number_value, physical_values,
    positive_species, priority_species, without_reduction_limits,
)

NUMBERS={'bus_capacity','boiler_capacity','bus_quantity','boiler_quantity','boiler_planned_quantity','daily_km','speed_kmh','annual_gas_m3','reference_efficiency','lead_days','boiler_applicants'}
TEXT={'portfolio_goal','mix_mode','portfolio_basis','budget_scope','portfolio_menu','vehicle_month','capacity_mode','execution_mode','view_purpose','constraint_action','uptake_basis','boiler_execution_stage','cost_detail'}
LABELS=dict(bus_capacity='지원·시공 가능한 대형 경유버스 상한',boiler_capacity='지원·시공 가능한 LNG 보일러 상한',
 daily_km='버스 일평균 주행거리',speed_kmh='버스 주행속도',annual_gas_m3='보일러 연간 기준 연료량',
 reference_efficiency='기존 보일러 열효율',lead_days='설치 준비기간',portfolio_goal='정책 효과의 우선순위',
 mix_mode='정책 조합 허용',portfolio_basis='공개 근거·대용 가정 검토',budget_scope='예산의 부담주체 범위',
 portfolio_menu='실행 정책 후보 범위',vehicle_month='버스 제작연월',capacity_mode='검토 물량의 근거',
 bus_quantity='실행할 대형 경유버스 고정 대수',boiler_quantity='실행할 LNG 보일러 고정 대수',
 execution_mode='고정 실행량 또는 최적화',view_purpose='질문 목적에 따른 결과 보기',constraint_action='정책 제외·조합 제한의 명시적 해제',
 boiler_applicants='보일러 지원 신청 가구 수',boiler_planned_quantity='당초 보일러 설치 계획',boiler_execution_stage='확인한 보일러 물량 단계',
 uptake_basis='신청·실행 물량의 구분',cost_detail='추가 비용 표시 요구')
CONFIRM='공개 근거·대용값으로 예비 비교'
MENU='연결된 차량 장치·LNG 보일러로 검토'


def supports_suggested_route(text, fields):
    """A display preference or an emissions mention does not choose this model."""
    if (fields.get('execution_scope') == 'outside_supported_menu'
            or fields.get('decision_context') not in (None, 'emissions_only')
            or re.search(r'운행\s*제한|통행\s*규제|가동\s*조정|전기차|전기버스',text)):
        return False
    if fields.get('execution_focus') or fields.get('portfolio_menu') == 'supported':
        return True
    if fields.get('objective') == 'min_cost':
        return any(key.endswith('minimum_tonnes') and value is not None for key,value in fields.items())
    return (fields.get('objective') == 'max_reduction' and fields.get('budget_million') is not None
            and fields.get('portfolio_goal') is not None)


_PLAIN_REDUCTION_CHOICE = re.compile(
    r'(?:확|최대한)\s*(?:줄이|줄일|줄여|낮추|낮출|낮춰)'
    r'|(?:좀\s*)?많이\s*(?:줄이는|줄일|낮추는|낮출).{0,15}(?:정책|대안|방안|걸로)'
    r'|(?:줄이는|낮추는)\s*데.{0,12}효과(?:가)?\s*(?:제일\s*|가장\s*)?큰\s*(?:정책|대안|방안)'
)


def extract(text,continue_portfolio=False,*,boiler_uptake_context=False,support_count=False):
    fields={}
    explicit=bool(re.search(r'정책\s*조합|포트폴리오|어떤\s*정책|어느\s*정책|무슨\s*정책|정책[^.\n]{0,20}(?:추천|최적|최고|가장\s*좋|골라)|효과적인\s*정책|동시\s*저감|(?:예산|지원금).{0,50}보일러|보일러.{0,50}(?:예산|조합|비교)',text,re.I))
    from .novice_language import broad_budget_policy
    explicit=explicit or broad_budget_policy(text)
    if re.search(r'운행\s*제한|가동\s*조정|전기차.*산업|산업.*전기차',text) and not re.search(r'정책\s*조합|포트폴리오|보일러|동시저감',text):explicit=False
    fixed_event=bool(re.search(r'확정|물량\s*고정|정해진\s*(?:물량|대수)|(?:설치|부착|교체|도입|지원).{0,8}(?:하면|했을\s*때|할\s*때|할게|하겠습니다)',text))
    effect_cue=bool(re.search(r'감축량|효과|얼마나|몇\s*(?:kg|톤)|계산|성과|지원액|지원금은',text,re.I))
    planned_numbers = set()
    if support_count:
        from .capacity_intake import planned_support_mentions

        planned_numbers = {match.start(1) for match in planned_support_mentions(text)}
    for key in ('bus_capacity','boiler_capacity'):
        noun=BUS_QUANTITY_SUBJECT if key.startswith('bus') else '보일러'
        pattern=noun+r'\s*(?P<qual>(?:(?:는|은|가|를|을|최대|상한|가능|대수|지원가능|정확히|총|:|까지)\s*)*)('+NUM+r')\s*대'
        m=next((match for match in re.finditer(pattern,text,re.I)
                if key != 'boiler_capacity' or match.start(2) not in planned_numbers),None)
        if m:
            value=number_value(m[2]);tail=text[m.end():m.end()+12]
            cap=bool(re.search(r'최대|상한|지원가능',m['qual']) or re.match(r'\s*(?:까지|가|는|를)?\s*(?:가능|이하|상한)',tail))
            exact='정확히' in m['qual'] or bool(re.search(r'각각|전량|정확히',text))
            fixed_count=bool(re.match(r'\s*(?:로|가|를)?\s*(?:물량\s*)?(?:고정|확정)',tail))
            effect_only=effect_cue and not re.search(r'최대|가장|추천|최적|어떤\s*정책|정책\s*조합',text)
            declared=bool(re.match(r'\s*(?:를|을)?\s*(?:교체|설치|지원|부착|도입)(?:할게|하겠습니다)',tail))
            is_fixed=not cap and (exact or fixed_count or fixed_event and effect_cue or effect_only or declared)
            fields[key.replace('_capacity','_quantity') if is_fixed else key]=value
            if is_fixed:fields['execution_mode']='fixed';fields['view_purpose']='effects'
    for key in ('daily_km','speed_kmh','annual_gas_m3','reference_efficiency','lead_days'):
        values=physical_values(key,text,text)
        if values:fields[key]=values[-1]
    # Retain the documented concise daily-distance label used by earlier clients.
    if 'daily_km' not in fields:
        m=re.search(r'주행거리\s*('+NUM+r')\s*km(?:/일|/대/일)?',text,re.I)
        if m:fields['daily_km']=number_value(m[1])
    if {'bus_capacity','boiler_capacity','bus_quantity','boiler_quantity'}&fields.keys():explicit=True
    zero_pair=re.search(r'(?:버스\s*(?:와|하고|·|,|및)\s*보일러|보일러\s*(?:와|하고|·|,|및)\s*버스)\s*(?:는|은|를|을)?\s*(?:모두|각각)\s*(?:최대|상한)?\s*0\s*대(?!\s*(?:가\s*)?아니)',text)
    if zero_pair:fields.update(bus_capacity=0.,boiler_capacity=0.);explicit=True
    applicants=re.search(r'(?:신청|참여)\s*(?:가구\s*수|가구|대수|수)?\s*(?:이|가|은|는)?\s*('+NUM+r')\s*가구',text)
    if applicants and ('보일러' in text or continue_portfolio):
        fields.update(boiler_applicants=number_value(applicants[1]),uptake_basis='needs_recheck');explicit=True
        if fields.get('boiler_capacity') is not None and '계획' in text and not re.search(r'상한|최대|이하|까지',text):
            fields['boiler_quantity']=fields.pop('boiler_capacity');fields.update(execution_mode='fixed',view_purpose='effects')
        if 'boiler_quantity' in fields and re.search(r'계획|목표|당초|처음|하려고|예정',text):
            fields['boiler_planned_quantity']=fields['boiler_quantity']
    if '보일러' in text or boiler_uptake_context and not re.search(r'버스|차량|공장|방지시설|항만|청소차',text):
        if plan:=re.search(r'(?:(?:당초|원래|초기)\s*)?(?:보일러\s*)?(?:설치\s*|지원\s*)?계획(?:\s*물량)?(?:만|은|는|이|가|을|를)?\s*('+NUM+r')\s*대',text):
            fields['boiler_planned_quantity']=number_value(plan[1])
            if applicants and 'boiler_quantity' not in fields and 'boiler_capacity' not in fields:
                fields.update(boiler_quantity=fields['boiler_planned_quantity'],execution_mode='fixed',view_purpose='effects')
        installed=re.search(r'(?:실제\s*(?:로\s*)?설치(?:\s*완료(?:된|한)?)?|설치\s*완료(?:된|한)?)(?:\s*물량|\s*대수)?(?:은|는|이|가|를)?\s*('+NUM+r')\s*대'
                            r'|실제\s*(?:로\s*)?(?:보일러\s*)?('+NUM+r')\s*대를?\s*설치(?:했|되었|완료)',text)
        if installed:
            fields.update(boiler_quantity=number_value(installed[1] or installed[2]),boiler_execution_stage='installed',
                          uptake_basis='confirmed_execution',execution_mode='fixed',view_purpose='effects')
        elif (boiler_uptake_context or 'boiler_planned_quantity' in fields or '정확히' in text) and (
                eligible:=re.search(r'(?:지원\s*)?적격\s*(?:(?:보일러|물량|대수)\s*)?(?:정확히\s*)?(?:은|는|이|가|를)?\s*('+NUM+r')\s*대',text)):
            fields.update(boiler_quantity=number_value(eligible[1]),boiler_execution_stage='eligible',
                          uptake_basis='confirmed_execution',execution_mode='fixed',view_purpose='effects')
        elif 'boiler_quantity' in fields and re.search(r'지원\s*적격\s*보일러',text):
            fields['boiler_execution_stage']='eligible'
    if re.search(r'보일러.{0,30}계획.{0,15}가정',text):fields['uptake_basis']='planned_scenario'
    if re.search(r'지원\s*적격\s*보일러|보일러.{0,25}실제(?:로)?\s*설치',text):fields['uptake_basis']='confirmed_execution'
    explicit=explicit or fields.get('execution_mode')=='fixed'
    # Natural investment horizons need not contain the legacy “년간” suffix.
    m=re.search(r'(?<![\d-])(-?\d{1,2})\s*년(?!식|도|\s*\d+월)(?:간|동안|투자|평가|검토|(?=[\s,?.!]|$))',text)
    if m:fields.update(years=float(m[1]),group='long')
    m=re.search(r'(20\d{2})[-./](0?[1-9]|1[012])\s*(?:제작|년식)',text)
    if m:fields['vehicle_month']=f'{int(m[1]):04}-{int(m[2]):02}'
    else:
        m=re.search(r'(20\d{2})\s*년식',text)
        if m:fields['vehicle_month']=m[1]+'-06'
    if re.search(r'단일\s*정책만|한\s*가지\s*정책만|단일만|조합\s*제외|복합\s*제외',text):fields['mix_mode']='single'
    if re.search(r'조합.{0,5}(?:하지\s*말|안\s*하|말고)|(?:한|1)\s*(?:가지\s*)?정책으로만',text):fields['mix_mode']='single'
    if re.search(r'조합\s*허용|복합\s*허용|여러\s*정책.{0,10}(?:함께|동시)',text):fields['mix_mode']='allow'
    for noun,action in [('버스','include_bus'),('보일러','include_boiler')]:
        if re.search(noun+r'\s*(?:도|를|을|는)?\s*(?:다시\s*)?(?:포함|추가|허용)',text):
            fields['constraint_action']=action;explicit=True
    if re.search(r'(?:조합|복합)\s*(?:제한을?\s*(?:풀|해제)|(?:도|은|을)?\s*(?:다시\s*)?허용)',text):
        fields.update(constraint_action='allow_mix',mix_mode='allow');explicit=True
    if re.search(r'보일러\s*(?:교체|지원)?\s*만',text):
        fields.update(bus_capacity=0.,mix_mode='single');explicit=True
    if re.search(r'(?:버스\s*(?:장치)?|차량\s*장치)\s*만',text):
        fields.update(boiler_capacity=0.,mix_mode='single');explicit=True
    for noun,key in [('버스','bus'),(r'차량\s*장치','bus'),('보일러','boiler')]:
        if re.search(noun+r'\s*(?:는|은|를|을)?\s*(?:빼|제외|하지\s*말|말고)',text):
            fields.update({key+'_capacity':0.,key+'_quantity':0.});explicit=True
    named=positive_species(text);priorities=priority_species(text,include_targets=not continue_portfolio)
    from .policy_navigation import TOPICS

    plain_reduction_choice = (len(set(named)) == 1 and named[0] in ('NOx','PM2.5')
                              and _PLAIN_REDUCTION_CHOICE.search(text)
                              and not any(re.search(pattern, text, re.I) for _, pattern, _, _ in TOPICS))
    # A secondary species requested for display must not replace the objective.
    if len(set(priorities))==1:fields['portfolio_goal']=priorities[0]
    elif len(set(named))==1 and (fields.get('execution_mode')=='fixed' or re.search(r'최소\s*(?:비용|지원금)',text)):
        fields['portfolio_goal']=named[0]
    elif explicit and len(set(named))==1 and re.search(r'성과|줄이|줄일|저감|감축|낮추',text):fields['portfolio_goal']=named[0]
    tradeoff=bool(re.search(r'절충|트레이드오프|공동\s*목표|효과별\s*비교|대표\s*대안',text))
    tradeoff=tradeoff or len(set(named))>1 and bool(re.search(r'둘\s*다\s*(?:최대|우선|감축|저감)|(?:최대|우선).{0,12}둘\s*다',text))
    if tradeoff:
        fields['portfolio_goal']='tradeoffs'
        fields['view_purpose']='comparison'
    cost_intent = without_reduction_limits(text)
    minimum_cost=bool(re.search(r'최소\s*(?:비용|(?:공공)?지원금)|(?:비용|지원금).{0,5}(?:가장\s*적|최소)|가장\s*적은\s*(?:비용|(?:공공)?지원금)|가장\s*저렴',cost_intent))
    if minimum_cost:fields.update(objective='min_cost',view_purpose='target')
    elif (plain_reduction_choice or maximizes_reduction_effect(text)
          or re.search(r'최대\s*감축|감축량\s*최대|가장\s*많이|가장\s*큰\s*감축(?!\s*(?:량|효과))',text)):
        fields['objective']='max_reduction'
    if plain_reduction_choice and fields.get('objective')=='max_reduction':
        explicit=True
    legacy=bool(re.search(r'운행\s*제한|통행\s*규제|가동\s*조정|전기차|전기버스|산업\s*저감시설',text))
    target_mass=bool(re.search(r'(?:NOx|질소산화물|PM[- ]?2\.5|초미세먼지|황산화물|SOx).{0,14}\d+(?:\.\d+)?\s*(?:kg|톤|t\b)',text,re.I))
    minimum_budget=bool(re.search(r'가장\s*저렴|최저\s*(?:비용|예산)|(?:공공\s*)?(?:예산|지원금|비용).{0,12}최소|최소.{0,12}(?:필요|예산|지원금)',cost_intent))
    minimum_budget=minimum_budget or bool(re.search(r'필요(?:한|할)?\s*(?:공공\s*)?(?:지원금|예산)|(?:지원금|예산).{0,8}(?:얼마|필요)',cost_intent))
    if not legacy and target_mass and (minimum_cost or minimum_budget):
        explicit=True;fields.update(objective='min_cost',view_purpose='target')
        if len(set(named))==1:fields['portfolio_goal']=named[0]
    if not legacy and target_mass and '조합' in text:explicit=True
    if len(set(named))==1 and fields.get('objective')=='max_reduction':fields.setdefault('portfolio_goal',named[0])
    if not legacy and (minimum_cost and re.search(r'공공\s*지원금',text) or named and fields.get('objective')=='max_reduction' and re.search(r'예산|지원금',text)):
        explicit=True
    if re.search(r'최적|추천|어떤\s*정책|배분|예산.{0,18}(?:최대|줄이면|줄여|늘려|바꿔)',text) and not fields.get('execution_mode')=='fixed':
        fields.setdefault('view_purpose','budget')
    if re.search(r'효과만|감축량만|정확한\s*감축량|얼마나\s*(?:줄|감축)|몇\s*(?:kg|톤)',text,re.I):fields.setdefault('view_purpose','effects')
    if re.search(r'단일.{0,30}(?:조합|복합)|(?:조합|복합).{0,30}단일|후보별|대안별',text):fields.setdefault('view_purpose','comparison')
    if re.search(r'왜.{0,24}(?:더\s*(?:나|좋)|유리|정책|대안)|(?:이|그)\s*정책.{0,16}(?:더\s*나|유리)',text):fields['view_purpose']='comparison'
    if re.search(r'실제\s*관측|근거|출처|실측|검증|신뢰구간|불확실|과거|관측|시계열|왜.{0,30}(?:추천|선택)',text):fields['view_purpose']='evidence'
    if re.search(r'(?:어떤|어느|무슨)\s*정책|정책.{0,15}(?:추천|최적)|최적화',text) and not fields.get('execution_mode')=='fixed':fields['execution_mode']='optimize'
    from .evidence_intake import extract as evidence_preference
    evidence=evidence_preference(text);fields.update(evidence)
    if evidence.get('portfolio_basis')=='references_confirmed':
        fields.pop('view_purpose',None);explicit=True
    if text=='현장 물량을 입력할게요':fields['capacity_mode']='site';explicit=True
    if text==MENU:fields['portfolio_menu']='supported';explicit=True
    if re.search(r'전체\s*사업비|총\s*사업비|전체\s*(?:설치비|투자비|비용)|초기비.{0,10}운영비.{0,10}(?:모두|전부|함께|포함)|설치비.{0,10}운영비.{0,10}(?:모두|전부|함께|포함)',text):fields['budget_scope']='total_project_cost'
    elif re.search(r'국비.{0,12}(?:시비|지방비).{0,12}(?:합산|합계)|공공지원금\s*(?:총액|합계)|합산\s*공공지원금',text):fields['budget_scope']='public_support_reserve'
    elif re.search(r'구비만|시비만|자체\s*재원|지방비만|(?:구비|시비)\s*예산',text):fields['budget_scope']='local_only'
    public_cap=bool(re.search(r'공공\s*지원금.{0,30}(?:까지만|한도|상한|만\s*쓰)',text))
    total_display=bool(re.search(r'(?:총|전체)\s*사업비.{0,14}(?:따로|보여|알려|표시)',text))
    total_cap=bool(re.search(r'(?:총|전체)\s*사업비.{0,10}(?:한도|상한|예산)|(?:총|전체)\s*사업비\s*(?:는|은)?\s*\d',text))
    if public_cap and total_display and not total_cap:
        fields.update(budget_scope='public_support_reserve',cost_detail='total_project_breakdown')
    if 'budget_scope' in fields:explicit=True
    if continue_portfolio and (fields or re.search(r'예산|기간|설치\s*준비|같은\s*조건|다시\s*계산|최소\s*비용',text)) and not re.search(r'운행\s*제한|가동\s*조정|전기차|실내|육상전력|도료',text):explicit=True
    return ('portfolio' if explicit else None),fields
