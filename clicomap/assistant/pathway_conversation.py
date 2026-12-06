"""Prepare staged-plan inputs without interpreting future observations as facts."""
from .conversation_state import archive_result

from copy import deepcopy
import re
from .extraction_grounding import MONEY_NUM,number_value

FEATURES={
 '예산 경로':r'년차|연차|첫해|첫\s*해|둘째|셋째|해마다|매년|이월|불용|반납|천천히|단계적|예산.*(?:늘|줄|삭감|확대)',
 '설치·효과 시차':r'준공|납품|인허가|늦|지연|안정|천천히|시운전|개월.*(?:뒤|후)|효과.*(?:시차|나타|올라)|언제부터|따라잡|마무리|앞당',
 '참여·시공 상한':r'참여|접속률|신청률|적격|시공|인력|물량\s*상한|설치\s*가능|실제\s*가능',
 '수명·반복 관리':r'수명|기존|이미|매몰|잔존|유지|운영비|관리비|필터\s*교체|가동|폐기|고장|성능.*떨어|효과.*낮아|추가\s*공모',
 '계절·달력 배분':r'월별|분기|상반기|하반기|계절|겨울|여름|동절기|영농철|성수기|방학|난방기|첫\s*겨울|봄철|지출시점',
 '성과 확인 후 분기':r'실측.*(?:미만|넘|따라)|시범|실적.*(?:목표|낮)|성과.*확인|성공|실패|관측값|시나리오\s*트리|본사업',
 '공동 효과·중복':r'공동|동시|중복|겹치|배출원\s*상한|SOx|NH3|암모니아|VOC|다른\s*물질|물질별',
 '목표·불확실성':r'마감|중간\s*목표|누적|저조|확률|기대값|효과.*범위|부족|목표.*불가능|저하|현재가치|단가.*(?:오르|올라|인하|내려)|가격표|B/C'
}
STRONG=r'년차|연차별|첫해|첫\s*해|둘째|셋째|천천히|단계적|이월|불용|매몰|잔존|시나리오\s*트리|성과.*확인|시범|예산.*삭감|효과.*시차|기간별\s*실행계획'
DYNAMIC=(r'수명|반복.{0,6}운영비|참여율|신청률|접속률|납품(?!사|업체|처)|인허가|시운전|준공|정기보수|영농철|성수기|방학|동절기|'
 r'연말|마감일|중간.{0,5}목표|상반기.*하반기|같은.{0,8}(?:굴뚝|배출원)|감축량.{0,8}겹치|'
 r'월별.{0,8}(?:사용량|실적|가동)|계절.{0,8}(?:사용|지출)|설치까지.{0,8}개월|공사가?.{0,5}개월|'
 r'효과.{0,20}(?:지연|나타|안정|올라|개선|늦)|성과.{0,10}올라|이미.*(?:설치|샀|발주)|'
 r'다음\s*연도|예산.{0,10}(?:모아서|나중)|시점|기간.*다르|지속.*기간|전기료.*오르|연료비.*상승|'
 r'단가.*(?:상승|내려|오르|올라)|가격표|현재가치|관측값|월\s*\d+\s*곳|실제\s*적격|운영률|가동률|'
 r'매년|해마다|분기마다|참여.{0,8}(?:저조|절반)|유지관리비|고장|폐기|난방기|추가\s*선석|병행')
_EXISTING_AND_NEW = re.compile(r'기존.*(?:유지|추가|신규)')
OPEN='기간별 실행계획 열기'


def includes_other_policy(text):
    from .policy_focus import outside_menu

    return outside_menu(text) or bool(re.search(r'산업|집진|방지시설|세륜|공사장|세탁소|도료|육상전원|선석|발전소|소각장|영농|비료|농가|암모니아|저장조',text))

def features(text):return [name for name,pattern in FEATURES.items() if re.search(pattern,text,re.I)]

def recognizes(text, *, voc_fields=None):
    from .target_basis import framed_targets,mask_goal_spans
    from .voc_intake import compares_materials
    from . import pathway_milestones as milestones

    text=mask_goal_spans(text,(span for _,span,_,_ in framed_targets(text)))
    if _EXISTING_AND_NEW.search(text) and not compares_materials(text, prior_fields=voc_fields):
        return True
    if milestones.recognizes(text):
        return True
    f=features(text)
    return bool(re.search(STRONG+'|'+DYNAMIC+r'|지출\s*상한|월\s*고정\s*(?:관리비|운영비)|용도별\s*(?:예산|교부금)|전용\s*교부금|계정별\s*재원',text,re.I) or len(f)>=3 and re.search(r'사업|정책|설비|집진|항만|보일러|버스|농가|음식점|청소|조리매연|장치',text))

def intake(text):
    """Literal annual money schedule only; no hidden allocation of multiple amounts."""
    stage={};issues=[];budget_issue_years=[];labels={'첫해':0,'첫 해':0,'둘째 해':1,'둘째해':1,'셋째 해':2,'셋째해':2}
    pattern=r'(첫\s*해|둘째\s*해|셋째\s*해|\d+\s*년차)\s*(?:는|은|에)?\s*(?:예산(?:은|는|이|을)?\s*)?('+MONEY_NUM+r')\s*원'
    for m in re.finditer(pattern,text):
        name=m[1];year=labels.get(name)
        if year is None:
            digits=re.search(r'\d+',name);year=int(digits[0])-1 if digits else None
        if year is not None:
            value=int(round(number_value(m[2])))
            if year in stage and stage[year]!=value:
                issues.append(f'{year+1}년차 예산이 두 금액으로 적혀 있습니다. 적용할 금액 하나를 알려주세요.')
                budget_issue_years.append(year)
            stage[year]=value
    timing={};timing_spans=[]
    from .pathway_intake import TIMING as patterns,AMBIGUOUS_RESPONSE
    timing_spans.extend(m.span() for m in re.finditer(AMBIGUOUS_RESPONSE,text))
    timing_spans.extend(m.span() for m in re.finditer(r'준공\s*후\s*\d+\s*개월',text))
    for key,pattern in patterns.items():
        matches=list(re.finditer(pattern,text));timing_spans.extend(m.span() for m in matches)
        values=[float(m[1])*(12 if key=='life_months' and m[2]=='년' else 1) for m in matches]
        if len(set(values))==1:timing[key]=values[0] if key=='ramp_months' else int(values[0])
    return dict(annual_budgets=stage,features=features(text),timing=timing,issues=issues,timing_spans=timing_spans,budget_issue_years=budget_issue_years)


def public_focus(draft,text):
    """Candidate selection is not a keyword union of all previous messages."""
    current=draft.get('public_focus')
    named=[pid for pid,word in [('bus','버스'),('boiler','보일러')] if word in text]
    if current is None and named:current='both' if len(named)==2 else named[0]
    if not re.search(r'매칭|국비|구비|시비|도비|재원|사용\s*가능',text):
        only=[pid for pid,word in [('bus','버스'),('boiler','보일러')]
              if re.search(word+r'\s*(?:는|를)?\s*만(?!\s*효과)',text)]
        excluded=[pid for pid,word in [('bus','버스'),('boiler','보일러')] if re.search(word+r'\s*(?:는|를)?\s*제외',text)]
        if len(only)==1 and (not excluded or only[0] not in excluded):current=only[0]
    return current

def try_respond(state,text,resources,*,today,use_llm=False,config=None):
    from . import pathway_order_windows as support_calendar
    from . import pathway_objective_intake as objectives
    from .pathway_edits import try_saved_financing_followup

    saved_edit=try_saved_financing_followup(state,text,use_llm=use_llm,config=config,today=today,regions=resources.get('regions',()))
    if saved_edit is not None:return saved_edit
    from .pathway_financing_edit import try_respond as financing_edit
    financing=financing_edit(state,text)
    if financing is not None:return financing
    from .pathway_funds import try_respond as fund_edit
    funds=fund_edit(state,text)
    if funds is not None:return funds
    from .pathway_fiscal import try_respond as fiscal_edit
    fiscal=fiscal_edit(state,text)
    if fiscal is not None:return fiscal
    from .pathway_performance import try_respond as performance_edit
    performance=performance_edit(state,text)
    if performance is not None:return performance
    from .pathway_edits import try_edit
    edited=try_edit(state,text,use_llm=use_llm,config=config,today=today)
    if edited is not None:return edited
    old=state or {};active=old.get('route')=='pathway'
    fresh=bool(re.search(r'새\s*질문|처음부터',text))
    voc_fields=old.get('fields',{}) if old.get('route')=='voc' and not fresh else None
    from . import pathway_milestones as milestones

    incoming_plan=recognizes(text,voc_fields=voc_fields)
    if fresh and not incoming_plan:return None
    prior_window=old.get('fields',{}).get('pathway_draft',{}).get('support_window') if active else None
    prior_milestones=old.get('fields',{}).get('pathway_draft',{}).get('effect_milestones',{}) if active and not fresh else {}
    if not active and text!=OPEN and not incoming_plan and not support_calendar.recognizes(text):return None
    from .conversation import new_state
    from .conversation_parse import local
    from .conversation_state import retain_turn
    from .provider import ProviderError

    window_extraction=None
    milestone_extraction=None
    timing_confirmation=False
    try:
        window_items=support_calendar.proposals(text,prior_window)
        window_extraction=support_calendar.verify(text,window_items,config if use_llm else None)
        timing_confirmation=True
        milestone_items=milestones.proposals(text,prior_milestones)
        if milestone_items and use_llm and config is not None:
            from .source_selection import select

            rows=[{k:v for k,v in item.items() if k!='span'} for item in milestone_items]
            milestone_extraction=select(text,rows,'설치 개시·완료 월, 발주 기간, 목표 효과까지의 기간·안정화 조건을 구분하세요. '
                                        '목표 효과가 나타나는 시점은 효과의 최초 발생일을 뜻하지 않습니다.',config)
    except ValueError as error:
        if not active:
            hold=new_state();hold['route']='pathway'
        else:hold=old
        answer=retain_turn(hold,text,str(error))
        reason='설치·발주 시점과 목표 효과의 기간을 확인합니다.' if timing_confirmation else '발주 가능 월과 운영 조건을 확인합니다.'
        answer['clarification']=dict(prompt=str(error),choices=[],reason=reason)
        if isinstance(error,ProviderError):
            answer['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return answer
    s=deepcopy(old or new_state());prior=s.get('result')
    archive_result(s)
    if fresh:s['fields']={}
    s['result']=None;s['revision']+=1;s['route']='pathway';s['question']=(('' if fresh else s.get('question',''))+'\n'+text).strip()[-4000:]
    s['messages'].append(dict(role='user',content=text))
    remaining=list(text)
    for item in milestone_items:
        a,b=item['span']
        remaining[a:b]=' '*(b-a)
    plan_text=''.join(remaining)
    inputs=intake(plan_text);period_text=list(plan_text)
    # Labeled lead/response/lifetime durations are not competing evaluation
    # windows. The original text and explicit clocks remain in the audit.
    for a,b in inputs['timing_spans']:period_text[a:b]=' '*(b-a)
    _,patch,issues=local(''.join(period_text),resources.get('regions',[]))
    previous_fields=s.get('fields',{})
    draft=deepcopy(previous_fields.get('pathway_draft',{}));draft.setdefault('annual_budgets',{});draft['annual_budgets'].update(inputs['annual_budgets'])
    for item in window_items:
        draft[item['key']]=item['value']
    if milestone_items:
        draft['effect_milestones']={**prior_milestones,**{item['key']:item['value'] for item in milestone_items}}
    for source,target in [('region','region'),('years','years'),('portfolio_goal','goal'),('primary_pollutant','goal')]:
        if source in previous_fields and target not in draft:draft[target]=previous_fields[source]
    draft.setdefault('timing',{});draft['timing'].update(inputs['timing'])
    draft['features']=sorted(set(draft.get('features',[]))|set(inputs['features']))
    if patch.get('region'):draft['region']=patch['region']
    if patch.get('years'):draft['years']=int(patch['years'])
    if (patch.get('portfolio_goal') or patch.get('primary_pollutant')) and (not draft.get('goal') or re.search(r'최대|우선|최우선|기준\s*물질',text)):
        draft['goal']=patch.get('portfolio_goal') or patch['primary_pollutant']
    budget_issues=draft.setdefault('budget_issues',{})
    for year in inputs['annual_budgets']:
        key=str(year)
        if year in inputs['budget_issue_years']:budget_issues[key]=f'{year+1}년차 예산이 두 금액으로 적혀 있습니다. 적용할 금액 하나를 알려주세요.'
        else:budget_issues.pop(key,None)
    draft['input_issues']=list(budget_issues.values())
    if patch.get('years') and draft.get('input_issues')==['평가 연수 밖의 연차 예산이 있습니다. 평가 기간과 예산을 맞춰주세요.']:
        draft['input_issues']=[]
    if draft.get('years') and any(int(year)>=draft['years'] for year in draft['annual_budgets']):
        draft['input_issues']=['평가 연수 밖의 연차 예산이 있습니다. 평가 기간과 예산을 맞춰주세요.']
    from .pathway_intake import merge,apply as apply_conditions
    draft=merge(draft,plan_text)
    start_match=re.search(r'(20\d{2})\s*년\s*(?:(\d{1,2})\s*월)?\s*(?:부터|시작)',plan_text)
    if start_match and (not draft.get('start') or re.search(r'(?:계획|평가)\s*시작|시작\s*월',text)):
        month=int(start_match[2] or 1)
        if 1<=month<=12:draft['start']=f'{start_match[1]}-{month:02d}'
    had_objective_question=bool(draft.get('objective_pending'))
    objectives.stage(draft,text)
    draft.pop('objective_pending',None)
    objective_plan=None
    try:objective_plan=objectives.inspect(draft)
    except objectives.ObjectiveInputError as error:
        draft['objective_pending']=dict(prompt=str(error),choices=error.choices,index=error.index)
    focus=public_focus(draft,text)
    if focus:draft['public_focus']=focus
    from .pathway_edits import PUBLIC
    if text==PUBLIC:draft['public_confirmed']=True
    preserved=deepcopy(s.get('fields',{}).get('pathway_request'))
    s['fields']={'pathway_draft':draft}
    if preserved:s['fields']['pathway_request']=preserved
    windows=re.findall(r'(매년\s*(?:\d{1,2}\s*[,·와과]\s*)*\d{1,2}\s*월.{0,30}?(?:설치|발주)(?:해줘|하기|한다)?)',text)
    if windows:draft['execution_commands']=windows
    from .pathway_edits import PUBLIC
    scope_confirmation=bool(previous_fields.get('pathway_draft',{}).get('pending_cohort_scope') and text.strip()=='신규 설치분만')
    from .pathway_financing import is_update
    source_ready=bool(draft.get('public_confirmed') and draft.get('source_funding') and is_update(text) and not draft.get('literal_issues'))
    objective_ready=bool(had_objective_question and objective_plan and draft.get('public_confirmed'))
    if (text==PUBLIC or scope_confirmation or source_ready or objective_ready) and not draft.get('objective_pending'):
        if text==PUBLIC and includes_other_policy(s.get('question','')):
            prompt='요청하신 정책의 비용·효과 자료가 있어야 그 후보로 월별 계획을 계산할 수 있습니다. 시설별 설치·운영비 또는 연간 감축 근거 중 가지고 계신 값을 알려주세요.'
            s['clarification']=dict(prompt=prompt,choices=[],reason='현재 질문에 명시한 후보를 유지합니다.')
            s['messages'].append(dict(role='assistant',content=prompt))
            return s
        from clicomap.planning.pathway_evidence import public_request
        start=draft.get('start')
        budgets=[draft['annual_budgets'].get(y,draft['annual_budgets'].get(str(y))) for y in range(draft.get('years',3))]
        if not 1<=draft.get('years',3)<=5:
            s['clarification']=dict(prompt='공개 참고 자동 계획은 1~5년입니다. 검토할 연수를 알려주세요.',choices=[],reason='근거와 평가 범위를 확인합니다.')
            s['messages'].append(dict(role='assistant',content=s['clarification']['prompt']))
            return s
        if start and draft.get('region') and not draft.get('input_issues') and all(value is not None for value in budgets):
            focus=draft.get('public_focus')
            if focus:
                try:req=public_request(resources,draft['region'],start,budgets,focus=focus,goal=draft.get('goal','NOx'))
                except (KeyError,ValueError,TypeError):
                    s['clarification']=dict(prompt='공개 단가·계수 자료의 준비 상태와 입력 범위를 확인해 주세요. 질문과 예산은 보존했습니다.',choices=[],reason='자료가 일치해야 계산합니다.')
                    s['messages'].append(dict(role='assistant',content=s['clarification']['prompt']))
                    return s
                if draft.get('execution_commands') and not draft.get('literal_operations'):
                    from .pathway_edits import edit_request
                    try:req,_=edit_request(req,';'.join(draft['execution_commands']))
                    except ValueError as error:
                        s['fields']['pathway_request']=req
                        s['fields']['pending_pathway_edit']=';'.join(draft['execution_commands'])
                        s['clarification']=dict(prompt=str(error),choices=[],reason='설치 월 조건을 확인하고 계산합니다.')
                        s['messages'].append(dict(role='assistant',content=str(error)))
                        return s
                applied=False
                try:
                    objective_sources=[]
                    req=apply_conditions(req,draft,objective_sources=objective_sources)
                    objective_extraction=objectives.verify(text,objective_sources,s['messages'],config if use_llm else None)
                    applied=True
                    calculated=calculate(s,req)
                except ValueError as error:
                    if isinstance(error,ProviderError):
                        s['extraction']=dict(message=text,interpreter='llm_rejected',read_only=True,
                                             failure_code=error.code,ai_updates={},applied_fields={})
                    if applied:s['fields']['pathway_request']=req
                    if getattr(error,'operation_keys',None):draft['pending_cohort_scope']=dict(keys=error.operation_keys)
                    choices=['신규 설치분만'] if getattr(error,'operation_keys',None) else getattr(error,'choices',[])
                    s['clarification']=dict(prompt=str(error),choices=choices,reason='원문 조건을 생략하지 않고 계산 범위·근거를 확인합니다.')
                    s['messages'].append(dict(role='assistant',content=str(error)))
                    return s
                calculated['messages'][-2]['content']=text
                if objective_extraction:calculated['extraction']=objective_extraction
                return calculated
    s['extraction']=dict(interpreter='local_pathway',applied_fields=deepcopy(s['fields']),local_updates=inputs,ai_updates={},conflicts=[],proposals=[])
    if window_extraction:s['extraction'].update(window_extraction)
    if milestone_extraction:
        applied={item['key']:item['value'] for item in milestone_extraction}
        s['extraction'].update(interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                               proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',
                                               reason='일정에서 확인한 역할로 보관') for item in milestone_extraction])
    if milestone_items and not (draft.get('literal_issues') or draft.get('input_issues') or draft.get('objective_pending')
                                or re.search(r'감축량|배출량|사업비|예산|운영비|최적화',text)):
        answer, question=milestones.reply(draft['effect_milestones'])
        s['clarification']=dict(prompt=question,choices=[],reason='설치 완료와 효과 도달 월을 확인합니다.') if question else None
        s['messages']=(s['messages']+[dict(role='assistant',content='\n\n'.join(filter(None,(answer,question))))])[-40:]
        return s
    detail=' · '.join(draft['features']) or '예산·설치·효과의 시간 경로'
    prompt='이 질문은 '+detail+'를 함께 확인해야 합니다. 아래 「기간별 실행계획」에서 연차별 예산, 설치 상한, 준비기간, 효과 지연·상승, 수명·관리비를 확인하면 월별 비용과 공동 감축량을 계산합니다.'
    if issues:prompt+=' 원문 확인: '+str(issues[0])
    if inputs['issues']:prompt+=' '+inputs['issues'][0]
    if not draft.get('region'):prompt+=' 대상 지역도 선택해 주세요.'
    if re.search(FEATURES['성과 확인 후 분기'],text):prompt+=' 성과 확인 후 증감액은 규칙과 판단 월의 관측값 또는 미래 성공/실패 가정값을 따로 입력합니다.'
    other=includes_other_policy(s['question'])
    if other:prompt+=' 해당 사업의 설치·운영비, 시행 물량과 효과 근거를 입력하면 월별 계획에 반영할 수 있습니다.'
    ready=draft.get('region') and draft.get('start') and draft.get('years') and 1<=draft['years']<=5 and not draft.get('input_issues') and all(draft['annual_budgets'].get(y,draft['annual_budgets'].get(str(y))) is not None for y in range(draft['years']))
    choices=[PUBLIC] if ready and not draft.get('literal_issues') and not draft.get('objective_pending') and not other else []
    if choices:prompt='공개 참고 후보의 단가·효과와 기본 재고·참여 가정으로 계획을 만들 수 있습니다. 계산 후에도 월별 예산과 정책 조건을 대화로 변경할 수 있습니다.'
    if choices and objective_plan is None:prompt+=' 현재 비교 기준은 '+draft.get('goal','NOx')+' 누적 직접 감축 최대화입니다. 다른 물질·목표를 원하면 계산 전에 대화로 바꿀 수 있습니다.'
    if choices and any(op['field'] in ('policy_cap','fixed_cost') for op in draft.get('literal_operations',{}).values()):prompt+=' 명시한 정책별 지출 상한·고정 관리비도 함께 적용하며 전체 가용 예산에 금액을 추가하지 않습니다.'
    if draft.get('input_issues'):prompt=draft['input_issues'][0]
    elif draft.get('literal_issues'):
        pending=next(iter(draft['literal_issues'].values()));prompt=pending['prompt'];choices=pending.get('choices',[])
    elif pending:=draft.get('objective_pending'):
        prompt=pending['prompt'];choices=pending['choices']
    elif window := draft.get('support_window'):
        condition='신규 지원·발주 가능 월은 '+support_calendar.describe(window)+'입니다.'
        if draft.get('start'):
            condition+=' 연차는 계획 시작월부터 12개월씩 셉니다.'
        if draft.get('support_keeps_operation'):
            condition+=' 앞서 준공한 시설은 기존 가동률로 계속 운영하는 조건을 반영했습니다.'
        if not choices:
            missing=[]
            if not draft.get('region'):missing.append('대상 지역')
            if not draft.get('start'):missing.append('계획 시작 연·월')
            if not draft.get('years'):missing.append('평가 기간')
            if not draft.get('public_focus') and not other:missing.append('지원할 사업')
            if not ready:missing.append('연차별 가용 예산')
            if other:missing.append('사업별 단가와 효과 근거')
            prompt=('이어서 '+', '.join(dict.fromkeys(missing))+'을 알려주세요.' if missing else prompt)
        prompt=condition+' '+prompt
    if objective_plan and not draft.get('objective_pending'):
        prompt+='\n\n'+objectives.summary(objective_plan)
    elif draft.get('objective_steps') and not draft.get('objective_pending'):
        missing=[label for key,label in (('region','대상 지역'),('start','시작 연·월'),('years','평가 기간')) if not draft.get(key)]
        if missing:
            prompt='입력한 감축 목표와 비교 기준을 보관했어요. '+', '.join(missing)+'을 알려주세요.'
    s['clarification']=dict(prompt=prompt,choices=choices,reason='원문에 없는 미래 예산·성능·실적을 만들지 않고 계획표 확인 후 계산합니다.')
    s['messages'].append(dict(role='assistant',content=prompt));s['messages']=s['messages'][-40:]
    return s

def calculate(state,request,observation_context=None):
    unresolved=state.get('fields',{}).get('pathway_draft',{}).get('literal_issues')
    if unresolved:raise ValueError(next(iter(unresolved.values()))['prompt'])
    from .pathway_source_funds import apply as apply_source_funds

    request=deepcopy(request)
    has_comparisons='comparisons' in request
    options=request.pop('comparisons',[])
    request=apply_source_funds(request,state.get('fields',{}).get('pathway_draft',{}))
    draft=deepcopy(state.get('fields',{}).get('pathway_draft',{}))
    draft.pop('followup_selection',None)
    draft.pop('followup_anchor',None)
    if 'conversation_source_funding' in request['provenance']:
        draft['source_funding']=deepcopy(request['provenance']['conversation_source_funding'])
    from clicomap.planning.pathway_service import assess
    from clicomap.reporting.policy_pathways import result
    from clicomap.planning.pathway_comparison import build
    original=deepcopy(request)
    if has_comparisons:
        original['comparisons']=deepcopy(options)
    s=deepcopy(state)
    archive_result(s)
    s['revision']+=1;s['route']='pathway';s['result']=result(assess(request),s.get('question','기간별 정책 실행계획'),build(request,options),options,observation_context)
    s['fields']={'pathway_request':original,'pathway_draft':draft}
    s['fields']['pathway_draft'].update(region=request['region'],goal=request['goal'],years=max(1,(request['months']+11)//12),annual_budgets={y:sum(request['budget_krw'][y*12:(y+1)*12]) for y in range((request['months']+11)//12)})
    s['clarification']=None;s['messages'].extend([dict(role='user',content='표에 정리한 실행 조건으로 계산해줘.'),dict(role='assistant',content=s['result']['summary'])]);s['messages']=s['messages'][-40:]
    return s
