"""Quoted fiscal limits: distinct from total cash and physical response."""
from copy import deepcopy
import re
from .extraction_grounding import MONEY_NUM,number_value
from .pathway_cohorts import preserve_response


def collect(text):
    operations={};issues={};period=None
    year=r'첫\s*해|둘째\s*해|셋째\s*해|\d+\s*년차|20\d{2}년|전체\s*기간'
    cap=r'(?P<policy>버스|보일러)\s*(?P<kind>예산|지출\s*상한)\s*(?:은|는|을|를|:)?\s*(?P<sign>[-−]?)\s*(?P<amount>'+MONEY_NUM+r')\s*원'
    fixed=r'(?P<fixed_policy>버스|보일러)\s*(?:전체\s*기간\s*)?(?:대당\s*)?월\s*고정\s*(?:관리비|운영비)\s*(?:은|는|을|를|:)?\s*(?P<fixed_sign>[-−]?)\s*(?P<fixed_amount>'+MONEY_NUM+r')\s*원'
    tokens=re.compile('(?P<period>'+year+')|'+cap+'|'+fixed+r'|(?P<end>(?<!\d)\.(?!\d)|[;\n])')
    for match in tokens.finditer(text):
        if match['end']:period=None;continue
        if match['period']:
            raw=match['period'].replace(' ','')
            if raw=='전체기간':period=dict(kind='all')
            elif re.fullmatch(r'20\d{2}년',raw):period=dict(kind='unconfirmed_month' if re.match(r'\s*\d{1,2}월',text[match.end():]) else 'calendar_year',year=int(raw[:4]))
            else:
                index={'첫해':0,'둘째해':1,'셋째해':2}.get(raw)
                period=dict(kind='plan_year',year=index if index is not None else int(re.search(r'\d+',raw)[0])-1)
            continue
        is_fixed=bool(match['fixed_policy']);word=match['fixed_policy'] if is_fixed else match['policy'];pid='bus' if word=='버스' else 'boiler'
        amount=int(round(number_value(match['fixed_amount'] if is_fixed else match['amount'])))
        key=('fixed_cost:' if is_fixed else 'policy_cap:')+pid
        if (match['fixed_sign'] if is_fixed else match['sign']):
            issues[key]=dict(field='fiscal',prompt=word+'의 비용·지출 상한은0원 이상이어야 합니다. 적용할 값과 기간을 다시 알려주세요.');continue
        if is_fixed:
            # A bare monthly unit price is a constant, never a guessed fixed share.
            if period and period['kind']!='all':
                issues[key]=dict(field='fiscal',prompt='고정 관리비의 적용 기간을 확인해 주세요. 현재 대화에서는 예: 보일러 전체 기간 대당 월 고정 관리비1만원처럼 전체 기간의 단가를 명시할 수 있습니다. 기간별 단가는 사업 입력 파일에서 조정할 수 있습니다.');continue
            operations[key]=dict(field='fixed_cost',policy=pid,amount=amount,quote=match[0]);continue
        if match['kind']=='예산':
            issues[key]=dict(field='fiscal',prompt=word+' 예산이 용도별 교부금인가요, 지정 기간의 설치·운영 합계 지출 상한인가요? 현재 자동 계산은 후자를 지원합니다. 예: 첫해 '+word+' 지출 상한'+str(amount)+'원. 남은 용도 재원의 다음 해 전용 금지는 별도 계정 추적이 필요합니다.');continue
        if period is None:
            issues[key]=dict(field='fiscal',prompt=word+' 용도 예산은 어느 기간의 설치·운영 합계 지출 상한인가요? 예: 첫해 '+word+' 지출 상한'+str(amount)+'원. 전체 가용 예산에 더하는 교부금과 구분합니다.');continue
        if period['kind']=='unconfirmed_month':
            issues[key]=dict(field='fiscal',prompt=word+' 월별 교부액과 지정 기간의 총 지출 상한을 구분해 주세요. 월 조건을 연간 상한으로 바꾸지 않았습니다. 예: 첫해 '+word+' 지출 상한'+str(amount)+'원. 월별 상한은 사업 입력 파일에서 정확한 시작·종료 월로 검토할 수 있습니다.');continue
        period_key=period['kind']+':'+str(period.get('year','all'));key+=':'+period_key
        if key in operations and operations[key]['amount']!=amount:
            issues[key]=dict(field='fiscal',prompt=word+' 같은 기간의 용도 예산이 두 금액입니다. 적용할 최종 상한 하나를 알려주세요.');continue
        operations[key]=dict(field='policy_cap',policy=pid,period=deepcopy(period),amount=amount,quote=match[0])
    if re.search(r'용도를?\s*바꾸지|전용\s*금지|용도\s*지정|별도\s*계정',text):
        issues['earmark_funding']=dict(field='fiscal',prompt='용도별 재원의 잔액·이월·전용 금지 조건을 보존했습니다. 현재 지원하는 지정 기간 지출 상한만으로는 다음 해 재원 전용까지 검증할 수 없습니다. 원래 조건의 충족을 보류하거나, 합산 재원만 별도 범위로 검토할 수 있습니다.',choices=['용도별 제약은 충족 판정에서 제외하고 합산 예산만 별도 검토'])
        issues={'earmark_funding':issues['earmark_funding'],**issues}
    if re.search(r'전체\s*사업비|총\s*사업비|민간\s*부담|민간\s*운영',text):
        for op in operations.values():op['declared_cost_scope']='project_cost'
    return operations,issues


@preserve_response
def apply(request,operations):
    from clicomap.planning.policy_pathways_v2 import promote
    from clicomap.planning.pathway_service import validate_request
    from clicomap.planning.policy_pathways import months
    r=validate_request(request) if request.get('schema') in (3,4) else promote(request)
    clock=months(r['start'],r['months']);n=r['months']
    for op in operations:
        if op.get('declared_cost_scope') and op['declared_cost_scope']!=r['cost_scope']:raise ValueError('현재 단가는 공공지원 지출입니다. 전체 사업비·민간 부담을 같은 지원금 예산에 합산하지 않았습니다. 동일한 비용 범위의 입력으로 구분해 주세요.')
        p=next((p for p in r['policies'] if p['id']==op['policy']),None)
        if p is None:raise ValueError('용도 예산·고정 관리비에 해당하는 정책 후보가 필요합니다.')
        if op['field']=='fixed_cost':
            if r['frozen_months']:raise ValueError('확정 과거가 있어 고정 관리비 변경의 적용 시점을 먼저 구분해야 합니다.')
            p['fixed_opex_krw']=[op['amount']]*n
        else:
            period=op['period'];kind=period['kind']
            indices=list(range(n)) if kind=='all' else [i for i,m in enumerate(clock) if int(m[:4])==period['year']] if kind=='calendar_year' else list(range(period['year']*12,min(n,(period['year']+1)*12)))
            if not indices:raise ValueError('용도 예산의 적용 기간이 평가 기간 밖입니다.')
            a,b=indices[0],indices[-1]
            if a<r['frozen_months']:raise ValueError('확정된 과거를 포함하는 지출 상한은 대화에서 덮어쓰지 않습니다.')
            r['policy_spend_limits']=[x for x in r['policy_spend_limits'] if (x['policy'],x['from_month'],x['through_month'])!=(op['policy'],a,b)]
            r['policy_spend_limits'].append(dict(policy=op['policy'],from_month=a,through_month=b,ceiling_krw=op['amount'],basis='사용자 지정 설치·운영 합계 지출 상한 · '+op['quote']))
        r['provenance'].setdefault('conversation_assumptions',[]).append('명시한 재정 시나리오 · 현장 실측 아님: '+op['quote'])
    return validate_request(r)


def try_respond(state,text):
    request=(state or {}).get('fields',{}).get('pathway_request')
    if not request or re.search(r'새\s*질문|처음부터',text):return None
    incoming,issues=collect(text);pending=state['fields'].get('pending_fiscal',{})
    if not (incoming or issues or pending):return None
    from .pathway_conversation import calculate
    s=deepcopy(state);context=(s.get('result') or {}).get('observation_context')
    if context is None:
        for item in reversed(s.get('history',[])):
            if item['result'].get('adapter_request',{}).get('fields',{}).get('pathway_request')==request:context=item['result'].get('observation_context');break
    if pending and text.strip()=='재정 변경 취소':
        s['fields'].pop('pending_fiscal',None);s=calculate(s,request,context)
        s['messages'][-2]['content']=text;s['messages'][-1]['content']='미확인 재정 변경을 취소하고 기존 조건으로 돌아왔습니다.\n\n'+s['result']['summary'];return s
    ops={**pending.get('operations',{}),**incoming};unresolved=deepcopy(pending.get('issues',{}))
    for key,op in incoming.items():
        unresolved.pop(key,None);unresolved.pop(('policy_cap:' if op['field']=='policy_cap' else 'fixed_cost:')+op['policy'],None)
    unresolved.update(issues)
    if state.get('result'):s['history']=(s.get('history',[])+[dict(revision=s['revision'],result=state['result'])])[-10:]
    s['result']=None
    try:
        if unresolved:raise ValueError(next(iter(unresolved.values()))['prompt'])
        # Other simultaneous edits must not be swallowed by a fiscal operation.
        from .pathway_intake import collect as collect_all
        all_ops=collect_all(text)
        money_count=len(re.findall(MONEY_NUM+r'\s*원',text))
        if all_ops['issues'] or any(o['field'] not in ('fixed_cost','policy_cap') for o in all_ops['operations'].values()) or re.search(r'가동률|참여율|효과\s*(?:지연|시차)|수명|준비\s*기간|설치\s*(?:중단|재개)|최대화|최소비용',text) or money_count>len(incoming):
            unresolved['mixed']=dict(field='fiscal',prompt='용도별 지출 상한·고정 관리비와 다른 변경이 함께 있습니다. 재정 변경을 취소한 뒤 각 변경을 따로 알려주세요. 다른 조건은 생략하지 않았습니다.')
            raise ValueError(unresolved['mixed']['prompt'])
        if not ops:raise ValueError('정책·기간·최종 재정 조건을 다시 알려주세요.')
        comparison=request.get('comparisons');plain={k:v for k,v in request.items() if k!='comparisons'}
        updated=apply(plain,ops.values())
        if comparison is not None:updated['comparisons']=deepcopy(comparison)
        s['question']=(s.get('question','')+'\n'+text)[-4000:];s=calculate(s,updated,context)
    except ValueError as error:
        s['revision']+=1;s['fields']['pending_fiscal']=dict(operations=ops,issues=unresolved)
        s['clarification']=dict(prompt=str(error),choices=['재정 변경 취소'],reason='지출 상한·단가의 범위와 총재원 제약을 함께 확인합니다.')
        s['messages'].extend([dict(role='user',content=text),dict(role='assistant',content=str(error))]);return s
    s['messages'][-2]['content']=text;s['messages'][-1]['content']='용도별 예산·고정 관리비를 반영해 다시 계산했습니다.\n\n'+s['result']['summary']
    return s
