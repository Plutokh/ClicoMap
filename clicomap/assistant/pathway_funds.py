"""Explicit ring-fenced grant declarations, with timing/expiry confirmation."""
from copy import deepcopy
import re
from .extraction_grounding import MONEY_NUM,number_value

CARRY='연차 첫월 교부 · 남은 전용 재원은 같은 정책으로 이월'
EXPIRE='연차 첫월 교부 · 남은 전용 재원은 연차말 불용'
ALLOCATE='기존 공통 재원에서 배정 · 총예산 유지'
ADDITIONAL='추가 교부로 반영 · 총예산 함께 변경'


def collect(text):
    mode=True if text==CARRY else False if text==EXPIRE else None
    operations={};issues={};cleared=[]
    if text in (ALLOCATE,ADDITIONAL):
        return {'fund_source':dict(field='fund_source',source='allocation' if text==ALLOCATE else 'additional',quote=text)},issues,['fund_source']
    if mode is not None:
        operations['fund_mode']=dict(field='fund_mode',carryover=mode,quote=text)
        return operations,issues,['fund_confirmation']
    explicit=bool(re.search(r'용도를?\s*바꾸지|전용\s*금지|전용\s*(?:예산|교부금|재원)|용도별\s*교부금|같은\s*정책.*이월',text))
    if not explicit:return operations,issues,cleared
    pattern=re.compile(r'(?P<year>첫\s*해|둘째\s*해|셋째\s*해|\d+\s*년차)|(?P<policy>버스|보일러)\s*(?:전용\s*)?(?:예산|교부금|재원)\s*(?:은|는|을|를|:)?\s*(?P<sign>[-−]?)\s*(?P<amount>'+MONEY_NUM+r')\s*원|(?P<unparsed>버스|보일러)\s*(?:전용\s*)?(?:예산|교부금|재원)|(?P<end>(?<!\d)\.(?!\d)|[;\n])')
    year=None;handled_rule=False
    for match in pattern.finditer(text):
        if match['end']:year=None;continue
        if match['year']:
            value=match['year'].replace(' ','');year={'첫해':0,'둘째해':1,'셋째해':2}.get(value)
            if year is None:year=int(re.search(r'\d+',value)[0])-1
            continue
        if match['unparsed']:
            # A scoped percentage rule is handled by the performance parser.
            if re.search(r'참여율.*(?:미만|이상)이면',text) and re.match(r'\s*예산\s*\d+(?:\.\d+)?%',text[match.end():]):handled_rule=True;continue
            pid='bus' if match['unparsed']=='버스' else 'boiler'
            cleared.append('policy_cap:'+pid)
            issues['fund_unparsed:'+pid+':'+str(year)]=dict(field='fund',prompt='전용 재원 조건을 읽지 못해 기존 금액으로 계산하지 않았습니다. 정책·연차·확정 금액을 알려주세요. 예: 둘째해 버스 전용 교부금1억원. 약·범위 금액을 임의의 한 값으로 바꾸지 않습니다.')
            continue
        pid='bus' if match['policy']=='버스' else 'boiler';key='fund_grant:'+pid+':'+str(year)
        cleared.append('policy_cap:'+pid)
        if match['sign'] or year is None or not 0<=year<10:
            issues[key]=dict(field='fund',prompt='용도별 교부액의 연차와0원 이상 금액을 알려주세요. 예: 첫해 버스 전용 교부금8천만원. 지출 상한과 구분합니다.');continue
        amount=int(round(number_value(match['amount'])))
        if re.search(r'(?:약|대략)\s*$',text[max(0,match.start()-5):match.start()]) or re.match(r'\s*(?:정도|쯤|이하|이상|이내)',text[match.end():]):
            issues['fund_uncertain:'+pid+':'+str(year)]=dict(field='fund',prompt='전용 교부액의 불확실한 범위를 단일 확정 금액으로 바꾸지 않았습니다. 비교할 금액 하나를 명시하거나 별도 시나리오로 나누어 주세요.');continue
        if key in operations and operations[key]['amount']!=amount:
            issues[key]=dict(field='fund',prompt='같은 정책·연차의 전용 교부액이 두 금액입니다. 최종 적용할 금액 하나를 알려주세요.');continue
        operations[key]=dict(field='fund_grant',policy=pid,year=year,amount=amount,quote=match[0])
        cleared.extend(['policy_cap:'+pid,'fund_grant:'+pid+':None',key,*[prefix+pid+':'+str(y) for prefix in ('fund_unparsed:','fund_uncertain:') for y in (None,year)]])
    if operations or issues:cleared.extend(['earmark','earmark_funding','fund_declaration'])
    elif not handled_rule:
        issues['fund_declaration']=dict(field='fund',prompt='용도를 유지할 정책별 재원과 연차·교부액을 알려주세요. 예: 첫해 버스 전용 교부금8천만원, 보일러 전용 교부금2천만원. 아직 배정액을 알 수 없어 합산 재원으로 대신 계산하지 않았습니다.')
        cleared.extend(['earmark','earmark_funding'])
    if operations:
        cleared.extend(['earmark','earmark_funding'])
        allocation=bool(re.search(r'기존\s*공통\s*재원|공통\s*재원에서.*배정|총예산\s*유지',text))
        additional=bool(re.search(r'추가\s*교부|추가\s*수입|총예산\s*(?:증액|함께\s*변경)',text))
        issues['fund_confirmation']=dict(field='fund',prompt='용도별 교부금으로 구분했습니다. 교부 시점과 남은 전용 재원의 이월·불용 조건을 확인해 주세요. '+('추가 교부로 전체 예산도 변경하는 시나리오입니다.' if additional and not allocation else '기존 총예산 안에서 배정하며 추가 수입으로 더하지 않는 검토입니다.'),choices=[CARRY,EXPIRE])
        if allocation!=additional:
            for op in operations.values():op['source']='allocation' if allocation else 'additional'
    if re.search(r'민간\s*부담|전체\s*사업비|총\s*사업비',text):
        for op in operations.values():op['declared_cost_scope']='project_cost'
    if operations and re.search(r'전액\s*(?:집행|사용)|모두\s*(?:집행|사용)|남기지|반드시.{0,12}집행',text):
        issues['fund_spending_commitment']=dict(field='fund',prompt='교부금 배정과 반드시 집행할 금액은 다른 제약입니다. 집행 마감과 최소 집행액을 별도로 확인해야 하므로 배정액을 모두 썼다고 간주하지 않습니다. 계정별 확정 월 지급액은 사업 입력 파일로 명시할 수 있습니다.')
    return operations,issues,cleared


from .pathway_cohorts import preserve_response


@preserve_response
def apply(request,operations,mode=None,source='allocation'):
    from clicomap.planning.policy_pathways_v3 import promote,validate_request
    r=deepcopy(request)
    if r.get('schema')!=3 and r['rules']:raise ValueError('용도별 계정을 나누기 전에 기존 성과 예산 규칙이 어느 계정을 변경할지 명시해 주세요. 전체 예산 규칙을 공통 계정만의 규칙으로 바꾸지 않았습니다.')
    r=promote(r);n=r['months'];known=r['provenance'].get('conversation_fund_mode')
    if mode is None:mode=known
    if type(mode) is not bool:raise ValueError('전용 재원의 교부 시점과 이월·불용 조건을 확인해 주세요.')
    shared=next((f for f in r['funds'] if f['id']=='shared' and f['policy'] is None),None)
    if shared is None or sum(f['policy'] is None for f in r['funds'])!=1:raise ValueError('전용 재원을 배정할 공통 계정 하나를 확인해야 합니다. 여러 공통 재원 중 하나를 임의 선택하지 않았습니다.')
    created=r['provenance'].setdefault('conversation_fund_ids',[])
    for op in operations:
        if op['field']!='fund_grant':continue
        if op.get('declared_cost_scope') and op['declared_cost_scope']!=r['cost_scope']:raise ValueError('현재 비용 범위는 공공지원금입니다. 민간 부담·전체 사업비를 공공지원 교부 계정으로 배정하지 않았습니다.')
        at=op['year']*12
        if not 0<=at<n:raise ValueError('교부 연차가 평가 기간 밖입니다.')
        if at<r['frozen_months']:raise ValueError('확정된 과거의 계정 교부·배정을 대화로 바꾸지 않습니다.')
        if not any(p['id']==op['policy'] for p in r['policies']):raise ValueError('전용 재원에 해당하는 정책 후보가 필요합니다.')
        fid='conversation_'+op['policy'];fund=next((f for f in r['funds'] if f['id']==fid),None)
        if fund and fid not in created:raise ValueError('기존 입력 파일의 계정을 대화 배정으로 덮어쓰지 않습니다. 해당 계정의 배정 범위를 확인해 주세요.')
        if fund is None:
            fund=dict(id=fid,name=('버스' if op['policy']=='bus' else '보일러')+' 전용 재원',policy=op['policy'],grants_krw=[0]*n,fixed_payments_krw=[None]*n,expiry_months=[],basis='대화에서 확인한 교부·이월 시나리오 · 현장 회계 실측 아님')
            r['funds'].append(fund);created.append(fid)
        delta=op['amount']-fund['grants_krw'][at]
        if source=='allocation':
            if shared['grants_krw'][at]<delta:raise ValueError('해당 교부 월의 공통 재원이 전용 배정액보다 부족합니다. 총예산을 늘리거나 다른 계정에서 전용한 것으로 가정하지 않았습니다.')
            shared['grants_krw'][at]-=delta
        elif source=='additional':r['budget_krw'][at]+=delta
        else:raise ValueError('기존 공통 재원에서 배정할지, 추가 교부로 총재원을 변경할지 확인해 주세요.')
        fund['grants_krw'][at]=op['amount']
        r['provenance'].setdefault('conversation_assumptions',[]).append('용도별 교부 시나리오: '+str(op['year']+1)+'년차 첫월 '+op['quote'])
        r['provenance']['conversation_assumptions'].append(ALLOCATE if source=='allocation' else ADDITIONAL)
    if r['frozen_months'] and mode!=known:raise ValueError('확정 지급이 있어 전용 계정의 이월·소멸 조건을 소급 변경하지 않습니다.')
    for fid in created:
        fund=next(f for f in r['funds'] if f['id']==fid)
        fund['expiry_months']=[] if mode else list(range(11,n,12))
    r['provenance']['conversation_fund_mode']=mode
    r['provenance'].setdefault('conversation_assumptions',[]).append(CARRY if mode else EXPIRE)
    if source=='additional':
        from clicomap.planning.pathway_delivery_bounds import refresh
        refresh(r)
    return validate_request(r)


def try_respond(state,text):
    request=(state or {}).get('fields',{}).get('pathway_request')
    if not request or re.search(r'새\s*질문|처음부터',text):return None
    if any(state['fields'].get(key) for key in ('pending_fiscal','pending_pathway_edit','pending_performance')):return None
    incoming,issues,cleared=collect(text);pending=state['fields'].get('pending_funds',{})
    if not (incoming or issues or pending):return None
    from .pathway_conversation import calculate
    s=deepcopy(state);context=(s.get('result') or {}).get('observation_context')
    if context is None:
        for item in reversed(s.get('history',[])):
            if item['result'].get('adapter_request',{}).get('fields',{}).get('pathway_request')==request:context=item['result'].get('observation_context');break
    if pending and text.strip()=='재원 변경 취소':
        s['fields'].pop('pending_funds',None);s=calculate(s,request,context);s['messages'][-2]['content']=text
        s['messages'][-1]['content']='미확인 재원 변경을 취소하고 기존 계획으로 돌아왔습니다.\n\n'+s['result']['summary'];return s
    operations={**pending.get('operations',{}),**incoming};unresolved=deepcopy(pending.get('issues',{}))
    texts=(pending.get('texts',[])+[text])[-10:]
    for key in cleared:unresolved.pop(key,None)
    unresolved.update(issues)
    mode=operations.get('fund_mode',{}).get('carryover',request['provenance'].get('conversation_fund_mode'))
    if type(mode) is bool:unresolved.pop('fund_confirmation',None)
    explicit_sources={op['source'] for op in operations.values() if 'source' in op}
    source=operations.get('fund_source',{}).get('source',next(iter(explicit_sources)) if len(explicit_sources)==1 else None)
    if any(op['field']=='fund_grant' for op in operations.values()) and source is None:
        unresolved['fund_source']=dict(prompt='이번 전용 교부액은 기존 공통 재원에서 배정하나요, 추가 교부로 전체 예산도 바꾸나요? 단위와 미래 시점을 유지한 채 재원 출처를 확인합니다.',choices=[ALLOCATE,ADDITIONAL])
    elif source:unresolved.pop('fund_source',None)
    if state.get('result'):s['history']=(s.get('history',[])+[dict(revision=s['revision'],result=state['result'])])[-10:]
    s['result']=None
    try:
        if unresolved:raise ValueError(next(iter(unresolved.values()))['prompt'])
        from .pathway_intake import collect as collect_all
        rest=collect_all(text)
        if any(op['field'] not in ('fund_grant','fund_mode','fund_source') for op in rest['operations'].values()) or len(re.findall(MONEY_NUM+r'\s*원',text))>sum(op['field']=='fund_grant' for op in incoming.values()):
            unresolved['mixed']=dict(prompt='전용 재원 배정과 다른 예산·정책 변경을 각각 알려주세요. 재원 변경을 취소한 뒤 나눠 검토할 수 있습니다. 다른 조건은 생략하지 않았습니다.')
            raise ValueError(unresolved['mixed']['prompt'])
        options=request.get('comparisons');plain={k:v for k,v in request.items() if k!='comparisons'}
        updated=apply(plain,list(operations.values()),mode,source=source or 'allocation')
        if options is not None:updated['comparisons']=deepcopy(options)
        s['question']=(s.get('question','')+'\n'+'\n'.join(texts))[-4000:];s=calculate(s,updated,context)
    except ValueError as error:
        s['revision']+=1;s['fields']['pending_funds']=dict(operations=operations,issues=unresolved,texts=texts)
        choices=next(iter(unresolved.values())).get('choices',[]) if unresolved else []
        s['clarification']=dict(prompt=str(error),choices=[*choices,'재원 변경 취소'],reason='총재원과 계정별 지급 가능 정책·이월 조건을 함께 확인합니다.')
        s['messages'].extend([dict(role='user',content=text),dict(role='assistant',content=str(error))]);return s
    s['messages'][-2]['content']=text;s['messages'][-1]['content']='계정별 교부·잔액과 전용 금지 조건을 반영했습니다.\n\n'+s['result']['summary'];return s
