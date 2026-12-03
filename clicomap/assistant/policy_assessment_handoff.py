"""Carry the scope of a sealed execution plan into a new assessment endpoint."""

import re
from datetime import date

from clicomap.planning.documents import fingerprint

from .conversation_state import result_revision
from .decision_context import wants_metric
from .extraction_grounding import MONEY_NUM, find_money
from .novice_language import budget_reply, negative_budget_issue
from .pathway_followup import _ALIASES
from .region_intake import resolve


NEW_CASE=re.compile(r'새\s*(?:질문|정책|사업|분석)|신규\s*(?:사업|정책)|처음부터')
CHANGE_SCOPE=re.compile(r'그\s*(?:정책|조건|안)|같은\s*(?:지역|기간|조건|정책)|기준|비교|순위|바꾸|대신|말고|다시|도\s*(?:보고|봐|알려)')
_MONTH=re.compile(r'(?<!\d)(20\d{2})\s*(?:[-.](1[0-2]|0?[1-9])(?!\d)|년\s*(1[0-2]|0?[1-9])\s*월)')
_ABSOLUTE_DAY=re.compile(r'(?<!\d)(20\d{2})(?:[-./](\d{1,2})[-./](\d{1,2})(?!\d)|\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일)')
_DURATION=re.compile(r'(?<!\d)(\d{1,3})\s*(개월|년)(?!\s*\d+\s*월)')
_BUDGET_LABEL=r'(?:예산|사업비|보조금|공공\s*지원금(?:\s*(?:합계|총액))?)'
_BUDGET_CHANGE=re.compile(rf'{_BUDGET_LABEL}\s*(?:(?:은|는|을|를|만|:|한도)\s*)*{MONEY_NUM}\s*(?:원|(?<=억)|(?<=만)|(?<=조))')
_MONEY_ALTERNATIVE=re.compile(rf'(?:원|억)\s*(?:에서|부터|~|또는|혹은|이나|과|와|,|，)\s*(?:{_BUDGET_LABEL}\s*)?{MONEY_NUM}\s*(?:원|(?<=억)|(?<=만)|(?<=조))')
_BUDGET_FOLLOWUP=re.compile(rf'(?:(?:이번(?:에는|엔)|예산만)\s*)({MONEY_NUM}\s*(?:원|억)\s*(?:으)?로)(?=\s*(?:계산|비교|변경|바꿔|[.!?]|$))')
_EXECUTION=re.compile(r'(?:시행률|가동률|참여율|설치\s*상한|차량\s*통행량|감축률)\s*(?:은|는|을|를|만)?\s*\d[\d.,]*\s*(?:%|퍼센트|대|곳|개소)|(?:가동|운영|작업)\s*일(?:수)?\s*(?:은|는|을|를|만)?\s*\d+\s*일')
_AMBIGUOUS_PERIOD=re.compile(r'또는|혹은|중\s*하나|(?:개월|년|일|월)(?:이나|나)\s*\d')
_NEW_CANDIDATE=re.compile(r'(?:새로운|다른|별도)\s*(?:정책|사업|대안)|(?:대신|말고)\s*(?:친환경\s*)?(?:보일러|버스|선박|항만|청소차|산업|공장)')
_SCOPE_NAMES=dict(region=r'(?:대상\s*)?(?:지역|시군구)',period=r'(?:평가\s*)?기간',
                  implementation=r'정책\s*(?:후보|구성|목록)|대안\s*(?:구성|목록)',
                  budget=r'(?:총\s*)?예산|사업비|보조금',execution=r'실행\s*조건|시행\s*조건')
_ORIGINAL=r'원래|최초|처음|당초'
_RESET_ALL=re.compile(rf'(?:{_ORIGINAL})\s*(?:분석\s*|평가\s*)?조건(?:\s*전체)?\s*(?:으?로|을\s*복원)')
_POLICY_EDIT=r'대신|말고|빼고|빼\s*줘|빼\s*주세요|제외|포함|추가|넣어|더해|(?:만|만으로)\s*(?:봐|검토|비교|평가|해|남겨|\s*$)'
_EFFECT_ROSTER_SUFFIX=re.compile(r'\s*(?:(?:정책|후보|대안)\s*)?(?:은|는|을|를|도)?\s*(?:'+_POLICY_EDIT+r')')
_ACTION_NAMES={'bus_pm_nox':('경유버스','버스 저감장치','버스'), 'lng_boiler':('LNG 보일러','친환경 보일러','보일러'),
               'bus':('경유버스','버스'), 'boiler':('LNG 보일러','친환경 보일러','보일러'),
               'vehicle_restriction':('차량 운행 제한','차량','자동차'), 'industrial_operation':('사업장','공장')}
_POLLUTANTS=('PM2.5','PM10','NOx','SOx','NH3','VOC')
_KEYS=('outcome_focus','region','period','population','implementation','budget','execution')
_APPLIED='assessment_handoff_'


def _summaries(doc):
    compounds=[]
    for name in _POLLUTANTS:
        if (row:=doc['totals'].get(name)) is not None:
            compounds.append(dict(name=name,low_kg=row['low_kg'],high_kg=row['high_kg'],
                                  known_low_kg=row['known_component_low_kg'],unknown=list(row['unknown_policies'])))
    return dict(spend_krw=doc['nominal_spend_krw'],pollutants=compounds)


def _pathway(result,doc,plan):
    clock=[row['month'] for row in doc['monthly']]
    def candidates(plan):
        return [dict(id=row['id'],name=row['name']) for row in plan['policies']]
    options=[]
    for item in result.get('comparison_documents',()):
        case=item['document']
        options.append(dict(name=item['name'],basis=item['basis'],policies=candidates(case['request']),
                            **_summaries(case)))
    return dict(start=clock[0],end=clock[-1],months=len(clock),days=None,
                period_label=f'{clock[0]}~{clock[-1]} · {len(clock)}개월',budget_label='이전 실행계획의 예산',
                policies=candidates(plan),budget_krw=sum(plan['budget_krw']),cost_label='모형상 사업 지출',
                scenarios=[dict(name='이전 실행계획',basis='저장된 모형 결과',policies=candidates(plan),**_summaries(doc)),*options])


def _t_to_kg_range(low,high):
    return (None if low is None else low*1000,None if high is None else high*1000)


def _alternatives(kind,doc,plan):
    if kind=='portfolio':
        from clicomap.planning.portfolio_units import window
    else:
        from clicomap.planning.integrated_policy import window

    start,end=window(plan)
    days=plan['days'] if plan.get('group')=='short' else None
    years=None if days else plan['years']
    span=f'{days}일' if days else f'{years}년'
    if kind=='portfolio':
        actions=doc['unit_response']['actions']
        policies=[dict(id=row['id'],name=row['name']) for row in actions]
        scenarios=[]
        for row in doc['candidates']:
            compounds=[]
            for name in _POLLUTANTS:
                minimum,maximum=_t_to_kg_range(row['minimum_reductions'].get(name),row['maximum_reductions'].get(name))
                evidence=row['component_evidence'].get(name,{})
                cases=evidence.get('known_by_case_kg',{})
                compounds.append(dict(name=name,low_kg=minimum,high_kg=maximum,
                                      known_low_kg=min(cases.values()) if cases else None,
                                      unknown=list(evidence.get('unknown_actions',()))))
            scenarios.append(dict(name=row['name'],basis='공개 단가·명시한 속도 경우의 지원금 예약·감축',
                                  policies=[item for item,qty in zip(policies,row['quantities'],strict=True) if qty],
                                  spend_krw=row['public_cost_krw'],pollutants=compounds))
        budget,cost_label,budget_label=plan['budget_krw'],'공공지원 예약액','이전 공공지원금 예산'
    else:
        policies=[dict(id=row['id'],name=row['name']) for row in doc['candidates'] if row['id']!='baseline']
        scenarios=[]
        for row in doc['candidates']:
            reductions=row.get('reductions',{'NOx':row.get('reduction_tonnes')})
            compounds=[]
            for name in _POLLUTANTS:
                amount=reductions.get(name)
                mass=amount*1000 if amount is not None else None
                compounds.append(dict(name=name,low_kg=mass,high_kg=mass,known_low_kg=mass,
                                      unknown=[] if mass is not None else [row['name']]))
            cost=row['gross_cost_million']
            scenarios.append(dict(name=row['name'],basis='입력 조건에서 산정한 비용·배출',
                                  policies=[p for p in policies if p['id']==row['id']],
                                  spend_krw=cost*1_000_000 if cost is not None else None,pollutants=compounds))
        cost_label,budget_label='조건부 총지출','이전 비교 예산'
        budget=plan['budget_million']*1_000_000 if plan['budget_million'] is not None else None
    execution_dates=[dict(name=row['name'],dates=row['active_dates']) for row in plan.get('candidates',())
                     if row.get('active_dates') and row['id']!='baseline']
    return dict(start=start.isoformat(),end=end.isoformat(),months=years*12 if years else None,days=days,
                period_label=f'{start.isoformat()}~{end.isoformat()} · {span}',policies=policies,
                scenarios=scenarios,cost_label=cost_label,budget_krw=budget,budget_label=budget_label,execution_dates=execution_dates)


def prior_plan(state):
    result=(state or {}).get('result') or {}
    kind=result.get('kind')
    doc=result.get('document') or {}
    plan=doc.get('request') or {}
    if not plan.get('region_name') or result.get('seal')!=fingerprint({key:value for key,value in result.items() if key!='seal'}):
        return None
    if kind=='pathway' and plan.get('policies') and doc.get('monthly'):
        detail=_pathway(result,doc,plan)
    elif ((kind=='comparison' and doc.get('kind') in ('integrated_policy_comparison','policy_demo_comparison'))
          or (kind=='portfolio' and doc.get('kind')=='municipal_policy_portfolio')):
        detail=_alternatives(kind,doc,plan)
        if kind=='comparison':
            from .policy_assessment_calendar import seed as calendar_seed
            from .policy_assessment_pair_calendar import seed as pair_seed

            if origin_calendar:=calendar_seed(result,doc,result['adapter_request']['fields']):
                detail['calendar']=origin_calendar
            if pair_calendar:=pair_seed(result):
                detail['pair_calendar']=pair_calendar
    else:
        return None
    return dict(revision=result_revision(state),seal=result['seal'],kind=kind,region=plan['region'],
                region_name=plan['region_name'],**detail)


def stored_record(state,source):
    for record in reversed(state.get('history',())):
        result=record['result']
        if record['revision']==source['revision'] and result.get('seal')==source['seal']:
            return record if source['seal']==fingerprint({key:value for key,value in result.items() if key!='seal'}) else None
    return None


def should_handoff(state,text):
    from .regional_iam_conversation import CONCENTRATION_FOCUS, HEALTH_OUTCOME, requests_assessment

    if not state or NEW_CASE.search(text):
        return False
    context=state.get('fields',{}).get('iam_request',{})
    if state.get('route')=='regional_iam':
        return bool(context.get('policy_handoff') and context.get('mode')=='project'
                    and (wants_metric(text,CONCENTRATION_FOCUS) or wants_metric(text,HEALTH_OUTCOME)
                         or is_scope_edit(context,text)))
    return bool(requests_assessment(text) and (state.get('result') or {}).get('kind') in ('pathway','comparison','portfolio')
                and (CHANGE_SCOPE.search(text) or wants_metric(text,CONCENTRATION_FOCUS) or wants_metric(text,HEALTH_OUTCOME)))


def seed(context,source):
    context['policy_handoff']=source
    context['mode']='project'
    context['region']=[source['region_name']]
    context['period']=[source['period_label']]
    context['implementation']=[item['name'] for item in source['policies']]
    context['handoff_target']=dict(region=source['region'],period='saved',
                                   policies=[item['id'] for item in source['policies']])


def _period_is_same(text,source,periods):
    concrete=[f"{m[1]}-{int(m[2] or m[3]):02d}" for m in _MONTH.finditer(text)]
    compact=_ABSOLUTE_DAY.sub(' ',' '.join(periods))
    try:
        dates=[date(int(m[1]),int(m[2] or m[4]),int(m[3] or m[5])) for m in _ABSOLUTE_DAY.finditer(text)]
    except ValueError:
        return False
    if len(dates)==2:
        if len(source['start'])==10:
            return [d.isoformat() for d in dates]==[source['start'],source['end']]
        from calendar import monthrange

        return (dates[0].day==1 and dates[1].day==monthrange(dates[1].year,dates[1].month)[1]
                and [d.isoformat()[:7] for d in dates]==[source['start'],source['end']])
    if len(dates)>2:
        return False
    if source['days']:
        if dates and dates[0].isoformat()!=source['start']:
            return False
        stated=re.findall(r'(?<!\d)(\d+)\s*일(?:간)?',compact)
        if not stated:
            stated=[str(n) for name,n in (('이틀',2),('사흘',3)) if name in compact]
        return (bool(dates) or not concrete) and bool(len(stated)==1 and int(stated[0])==source['days'])
    if dates and dates[0].isoformat()!=source['start'] and dates[0].isoformat()!=source['start']+'-01':
        return False
    size=[(int(m[1])*(12 if m[2]=='년' else 1)) for m in _DURATION.finditer(compact)]
    if len(concrete)==2 and len(source['start'])==7:
        return concrete==[source['start'],source['end']]
    if len(size)==1 and (not concrete or concrete==[source['start']]):
        return size[0]==source['months']
    return False


def _policy_refs(text,source):
    refs=[]
    for policy in source['policies']:
        terms={re.sub(r'\s+','',term) for term in (policy['name'],*_ALIASES.get(policy['id'],()),*_ACTION_NAMES.get(policy['id'],()))}
        pattern='|'.join(r'\s*'.join(map(re.escape,term)) for term in sorted(terms,key=lambda term:(-len(term),term)))
        refs.extend((m.start(),m.end(),policy['id']) for m in re.finditer(pattern,text))
    return sorted((start,end,key) for start,end,key in refs if not any(
        other_start<=start and other_end>=end and (other_start,other_end)!=(start,end)
        for other_start,other_end,_ in refs))


def _scope_references(text):
    """Distinguish an explicit original condition from the current condition."""
    operations={}
    if match:=_RESET_ALL.search(text):
        operations={key:('restore',match[0]) for key in _SCOPE_NAMES}
    for key,name in _SCOPE_NAMES.items():
        restore=rf'(?:{_ORIGINAL})\s*(?:{name})\s*(?:으?로|(?:을|를)?\s*복원)|(?:{name})\s*(?:은|는|을|를|만)?\s*(?:{_ORIGINAL})\s*(?:대로|(?:값|조건)으로)'
        keep=rf'(?:같은|동일한)\s*(?:{name})|(?:{name})\s*(?:은|는|을|를|만)?\s*(?:그대로|유지)'
        if match:=re.search(restore,text):
            operations[key]=('restore',match[0])
        elif key not in operations and (match:=re.search(keep,text)):
            operations[key]=('keep',match[0])
    return operations


def is_scope_edit(context,text):
    from .policy_assessment_operations import split_turn
    from .policy_assessment_calendar import recognizes as calendar_edit
    from .policy_assessment_pair_calendar import recognizes as pair_edit

    pending=context.get('handoff_questions',{})
    dated_edit=_ABSOLUTE_DAY.search(text) and re.search(r'기간|평가|시작|종료|부터|까지|변경|바꿔',text)
    if (_scope_references(text) or _BUDGET_CHANGE.search(text) or _BUDGET_FOLLOWUP.search(text) or negative_budget_issue(text)
            or _EXECUTION.search(text) or split_turn(text)[0] or dated_edit or calendar_edit(context,text) or pair_edit(context,text)
            or 'budget' in pending and re.fullmatch(rf'\s*{MONEY_NUM}\s*(?:원|억)(?:(?:으)?로|입니다)?[.!]?',text)):
        return not re.search(r'얼마|몇\s*(?:대|가구|곳)|최대\s*가능',text) or bool(re.search(r'바꿔|돌려|고정|적용|유지',text))
    return bool(('implementation' in pending or re.search(_POLICY_EDIT,text)) and _policy_refs(text,context['policy_handoff']))


def _policy_selection(source,selected,refs,text):
    from itertools import groupby

    groups=[(span,{row[2] for row in matches}) for span,matches in groupby(refs,key=lambda row:row[:2])]
    included,excluded=set(),set()
    for i,((_,end),policies) in enumerate(groups):
        after=text[end:groups[i+1][0][0] if i+1<len(groups) else len(text)]
        if re.match(r'\s*(?:(?:정책|후보|대안)\s*)?(?:은|는|을|를|만|도)?\s*(?:말고|대신|제외|빼|(?:추가|포함)하지\s*말)',after):
            excluded.update(policies)
        else:
            included.update(policies)
    only=re.search(r'만\s*(?:으로|봐|검토|비교|평가|해|남겨|$)',text)
    adding=re.search(r'포함|추가|넣어|더해',text)
    keep_current=not only and (adding or excluded)
    candidates=(set(selected) if keep_current else set()) | included
    return [item['id'] for item in source['policies'] if item['id'] in candidates-excluded]


def _use_source(context,key):
    source,target=context['policy_handoff'],context['handoff_target']
    if key=='region':
        target['region']=source['region']
        context[key]=[source['region_name']]
    elif key=='period':
        target['period']='saved'
        context[key]=[source['period_label']]
    elif key=='implementation':
        target['policies']=[item['id'] for item in source['policies']]
        context[key]=[item['name'] for item in source['policies']]
    else:
        target.pop(key+'_changed',None)
        if key=='budget':
            target.pop('budget_krw',None)


def _reference_value(context,key):
    source=context['policy_handoff']
    if key=='budget':
        return f"{source['budget_krw']:,}원" if source['budget_krw'] is not None else '저장된 예산 조건 없음'
    if key=='execution':
        return '저장된 실행 조건'
    return ' / '.join(context[key])


def update(context,text,spans,regions,focus,outcome_quote,*,today=None,emission_inputs=False):
    """Update only explicitly stated targets; the saved record remains an immutable reference."""
    from .region_intake import has_explicit_area
    from .policy_assessment_operations import split_turn
    from . import policy_assessment_calendar as schedule
    from . import policy_assessment_pair_calendar as paired_schedule
    from .policy_dates import without_source_dates

    source=context['policy_handoff']
    target=context['handoff_target']
    typed=context.setdefault('handoff_literals',{})
    pending=context.setdefault('handoff_questions',{})
    context['outcome_focus']=focus
    if outcome_quote:
        typed['outcome_focus']=dict(quote=outcome_quote,value=focus,label='바꾼 평가 기준')
        context['outcome']=[outcome_quote]
    operating,scope_text=split_turn(text,today)
    execution=_EXECUTION.search(text)
    local={key:list(dict.fromkeys(row['quote'] for row in spans if row['kind']==key and
                                  (key!='period' or (not operating or row['quote'] in scope_text) and
                                   (not execution or row['quote'] not in execution[0]))))
           for key in ('region','period','population')}
    operations=_scope_references(text)
    labels=dict(region='이번 평가 지역',period='이번 평가 기간',implementation='이번에 지정한 정책 후보',
                budget='이번 평가 예산 조건',execution='이번 평가 실행 조건')
    for key,(verb,quote) in operations.items():
        if verb=='restore':
            _use_source(context,key)
            if key in ('period','execution'):
                schedule.restore(context,key)
                paired_schedule.restore(context,key)
                pending.pop('calendar',None)
            if key=='execution':
                context.pop('handoff_operations',None)
                context.pop('handoff_unmapped_operation',None)
            typed[key]=dict(quote=quote,value=_reference_value(context,key),label=labels[key],basis='처음 계산의 조건으로 복원')
        pending.pop(key,None)

    region,issue=resolve(text,regions)
    if issue:
        pending['region']=str(issue)
    elif region:
        label=next(row['name'] for row in regions if row['code']==region)
        context['region']=[label]
        target['region']=region
        quote=next((word for word in sorted(local['region'],key=len,reverse=True) if word in text),text)
        typed['region']=dict(quote=quote,value=label,label='이번 평가 지역')
        pending.pop('region',None)
    elif local['region'] or has_explicit_area(text):
        if not local['region']:
            pending['region']='이번 평가 지역의 시도와 시군구를 확인해 주세요.'
        else:
            context['region']=local['region']
            target['region']=None
            typed['region']=dict(quote=text if len(local['region'])>1 else local['region'][0],
                                 value=' / '.join(local['region']),label='이번 평가 지역')
            pending.pop('region',None)

    calendar_consumed,calendar_issue=schedule.update(context,text)
    pair_consumed,pair_issue,standalone=paired_schedule.update(context,text)
    if pair_consumed:
        calendar_consumed,calendar_issue=True,pair_issue
    if calendar_consumed:
        pending.pop('period',None)
        if calendar_issue:
            pending['calendar']=calendar_issue
        else:
            pending.pop('calendar',None)
        if (packet:=context.get('handoff_calendar')) and packet.get('counted'):
            if any(key in packet['evidence'] for key in ('start','end','days','months')):
                evidence=next((packet['evidence'][key] for key in ('end','days','months','start') if key in packet['evidence']))
                typed['period']=dict(quote=evidence['quote'],value=' / '.join(context['period']),label='이번 평가 기간')
        if pair_consumed and (shared:=context['handoff_pair_calendar']['evidence'].get('window')):
            evidence=next((shared[key] for key in ('end','days','months','start') if key in shared),None)
            if evidence:
                typed['period']=dict(quote=evidence['quote'],value=' / '.join(context['period']),label='이번 공통 평가 기간')
    period_text=without_source_dates(scope_text if operating else text)[0]
    local['period']=[word for word in local['period'] if word in period_text]
    dates=list(_ABSOLUTE_DAY.finditer(period_text))
    if not calendar_consumed and len(local['period'])+len(dates)>1 and _AMBIGUOUS_PERIOD.search(period_text):
        pending['period']='한 번에 검토할 평가 기간을 하나로 정해 주세요.'
    elif not calendar_consumed and (local['period'] or dates):
        same=_period_is_same(period_text,source,local['period'])
        extra_periods=[_ABSOLUTE_DAY.sub('',word).strip() for word in local['period']]
        period_parts=[match[0] for match in dates]+[word for word in extra_periods if word]
        context['period']=([source['period_label']] if same else period_parts)
        target['period']='saved' if same else 'changed'
        typed['period']=dict(quote=period_parts[0] if len(period_parts)==1 else text,
                             value=' / '.join(context['period']),label='이번 평가 기간')
        pending.pop('period',None)
    if local['population']:
        context['population']=local['population']
        typed['population']=dict(quote=local['population'][0] if len(local['population'])==1 else text,
                                 value=' / '.join(local['population']),label='이번 평가 대상 집단')
    candidate_text=standalone if pair_consumed else scope_text if operating else text
    refs=_policy_refs(candidate_text,source)
    if emission_inputs and 'implementation' not in pending:
        refs=[(start,end,key) for start,end,key in refs if _EFFECT_ROSTER_SUFFIX.match(candidate_text,end)]
    if (candidate:=_NEW_CANDIDATE.search(candidate_text)) and not any(start>=candidate.start() for start,_,_ in refs):
        context['implementation']=[text]
        target['policies']=[]
        typed['implementation']=dict(quote=text,value=text,label='새로 지정한 사업 조건')
        pending.pop('implementation',None)
    elif refs:
        policy_ids=_policy_selection(source,target['policies'],refs,candidate_text)
        if policy_ids:
            context['implementation']=[item['name'] for item in source['policies'] if item['id'] in policy_ids]
            target['policies']=policy_ids
            typed['implementation']=dict(quote=text,value=' / '.join(context['implementation']),label='이번에 지정한 정책 후보')
            pending.pop('implementation',None)
        else:
            pending['implementation']='남는 정책 후보가 없습니다. 이번 평가에 포함할 정책을 알려주세요.'
    if issue:=negative_budget_issue(text):
        pending['budget']=str(issue)
    elif (labelled:=_BUDGET_CHANGE.search(text)) or (implicit:=_BUDGET_FOLLOWUP.search(text)) or 'budget' in pending:
        try:
            amount=find_money(text,_BUDGET_LABEL) if labelled else budget_reply(implicit[1] if implicit else text)
        except ValueError:
            amount=None
        alternative=_MONEY_ALTERNATIVE.search(text)
        if alternative and not (amount is not None and re.search(r'에서.*(?:으)?로',alternative[0]+text[alternative.end():])):
            pending['budget']='한 번에 적용할 예산 한도를 하나로 알려주세요.'
        elif amount is not None and amount>=0:
            amount=round(amount*1_000_000,6)
            target['budget_changed']=amount!=source['budget_krw']
            if target['budget_changed']:
                target['budget_krw']=amount
            else:
                target.pop('budget_krw',None)
            typed['budget']=dict(quote=text if labelled or not implicit else implicit[0],
                                 value=f'{amount:,g}원' if not amount.is_integer() else f'{int(amount):,}원',
                                 label='이번 평가 예산 조건')
            pending.pop('budget',None)
    if operating:
        prior=context.setdefault('handoff_operations',[])
        serial=max((row.get('turn',0) for row in prior),default=0)+1
        prior.extend(dict(op,turn=serial) for op in operating)
        target['execution_changed']=True
        quote=operating[0]['clause'] if len(operating)==1 else text
        typed['execution']=dict(quote=quote,value=' / '.join(op['display'] for op in context['handoff_operations']),label='새로 제시한 실행 조건')
    unmapped=next((match for match in _EXECUTION.finditer(scope_text if operating else text)
                   if not (emission_inputs and match[0].startswith('감축률'))),None)
    if unmapped:
        context['handoff_unmapped_operation']=unmapped[0]
        target['execution_changed']=True
        typed['execution']=dict(quote=unmapped[0],value=unmapped[0],label='새로 제시한 실행 조건')
    if context.get('handoff_pair_calendar'):
        paired_schedule.refresh(context)
        if issue:=paired_schedule.question(context):
            pending['calendar']=issue
        else:
            pending.pop('calendar',None)
    return next(iter(pending.values()),None)


def confirm(context,text,messages,config):
    from .source_draft import evidenced_quotes
    from .source_selection import select

    typed=context.get('handoff_literals',{})
    available=set(evidenced_quotes((item['quote'] for item in typed.values()),messages))
    rows=[dict(key=_APPLIED+key,**typed[key]) for key in _KEYS if key in typed and typed[key]['quote'] in available]
    if not rows:
        return []
    question='\n'.join(dict.fromkeys([text,*(row['quote'] for row in rows)]))
    return select(question,rows,'이전에 저장된 실행계획을 대기·노출 또는 건강 평가에 연결하는 입력 확인입니다. '
                  '제시된 지역·기간·대상·결과의 원문만 확인하고 이전 배출량을 농도나 건강편익으로 바꾸지 마세요.',config)


def input_values(context):
    if context.get('mode')!='project' or not context.get('policy_handoff'):
        return {}
    values={}
    for key,item in context.get('handoff_literals',{}).items():
        name=_APPLIED+key
        values[name]=item['value']
        if key=='outcome_focus':
            values[name+'_basis']=context.get('outcome_focus')
        elif key in ('region','period','implementation','population'):
            values[name+'_basis']=context.get(key)
        elif key=='budget':
            values[name+'_basis']=context['handoff_target'].get('budget_changed')
        else:
            values[name+'_basis']=context['handoff_target'].get('execution_changed')
    return values


def source_scope_matches(context,scenario):
    source,target=context['policy_handoff'],context['handoff_target']
    selected,used=set(target['policies']),{row['id'] for row in scenario['policies']}
    return (target['region']==source['region'] and target['period']=='saved'
            and not (target.get('budget_changed') or target.get('execution_changed') or target.get('calendar_changed')
                     or used.intersection(target.get('candidate_calendar_changes',())))
            and bool(selected) and bool(used) and (selected==used if source['kind']=='pathway' else used<=selected))
