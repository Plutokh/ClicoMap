"""Source grants are declared cash accounts, never inferred matching payments."""
from copy import deepcopy
import re

from .extraction_grounding import MONEY_NUM,number_value

SOURCES={'national':'국비','city':'시비','district':'구비','province':'도비','county':'군비','local':'지방비'}
NAMES={v:k for k,v in SOURCES.items()}
NAME=r'(?<![가-힣])(?:'+'|'.join(NAMES)+r')(?=은|는|이|가|로|를|와|과|지원|예산|재원|매칭|부담|[-−\d\s:,.·%영공일이삼사오육칠팔구십백천만억조]|$)'
GRANT_AMOUNT=r'(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(?:에)?\s*('+MONEY_NUM+r')\s*원'
GRANT='('+NAME+r')\s*(?:은|는)?\s*'+GRANT_AMOUNT+r'\s*교부'
GRANT_LIST=rf'({NAME})\s*(?:은|는)?\s*(?P<schedule>(?:{GRANT_AMOUNT}\s*[,，]\s*)+{GRANT_AMOUNT})\s*교부'


def merge(draft,text):
    from .funding_intake import extract
    r=deepcopy(draft)
    single=list(re.finditer(GRANT,text))
    schedules=list(re.finditer(GRANT_LIST,text))
    declarations=[(item[1],item[2],item[3],item[4]) for item in single]
    for schedule in schedules:
        declarations.extend((schedule[1],item[1],item[2],item[3]) for item in re.finditer(GRANT_AMOUNT,schedule['schedule']))
    matches=[*single,*schedules];masked=list(text)
    for item in matches:masked[item.start():item.end()]=' '*(item.end()-item.start())
    patch,_=extract(''.join(masked))
    mentioned=bool(re.search(NAME,text))
    active=bool(r.get('source_funding'))
    deadline=bool(re.search(r'연말까지\s*집행',text))
    from .pathway_financing import is_update
    if not (mentioned or active or deadline or is_update(text)):return r
    state=r.setdefault('source_funding',dict(amounts_krw={},shares={},grants={},expiry={},mode=None,quotes=[]))
    basis=state.setdefault('amount_basis',{})
    errors=state.setdefault('entry_issues',{})
    eligibility=state.setdefault('eligibility',{})
    state['quotes']=(state['quotes']+[text])[-20:]
    for key,name in SOURCES.items():
        if re.search(re.escape(name)+r'\s*교부\s*일정을\s*초기화',text):
            state['grants'][key]={}
            for error in list(errors):
                if error.startswith('grant:'+key+':'):errors.pop(error)
            if basis.get(key)!='declared_total':state['amounts_krw'][key]=0
    if deadline or re.search(r'(?:전액|모두|전부)\s*집행',text):state['deadline_question']=True
    if re.search(r'전액\s*집행\s*의무\s*(?:는|가)?\s*없|잔액\s*불용\s*기한만',text):
        state['spending_rule']='expiry_only'
    elif re.search(r'(?:전액|모두|전부)\s*(?:반드시\s*)?집행',text):state['spending_rule']='mandatory'
    for key in SOURCES:
        if key+'_fund_krw' in patch:
            state['amounts_krw'][key]=patch[key+'_fund_krw'];basis[key]='declared_total'
            errors.pop('amount:'+key,None)
        if key+'_amount' in patch.get('funding_pending','').split('|'):
            errors['amount:'+key]=SOURCES[key]+' 총액이 여러 값 또는 정정 표현입니다. 최종 확정 금액을 명시해 주세요. 이전 금액으로 대신 계산하지 않습니다.'
    for match in re.finditer('('+NAME+r')\s*(?:은|는)?\s*(?:모든|전체)\s*(?:후보|정책|사업)(?:에)?\s*사용\s*가능',text):
        eligibility[NAMES[match[1]]]='all'
    for match in re.finditer('('+NAME+r')\s*(?:은|는)?\s*(버스|보일러)(?:에)?만\s*사용\s*가능',text):
        eligibility[NAMES[match[1]]]='bus' if match[2]=='버스' else 'boiler'
    independent=bool(re.search(r'재원별\s*매칭(?:비율)?\s*(?:은|이|가)?\s*없|매칭\s*(?:없음|없이)',text))
    if independent and not state['shares']:
        state['mode']='independent'
    elif '매칭' in text and not independent:state['mode']='matching'
    # Explicit source + month + amount is required; annual totals cannot reveal arrival dates.
    seen={};conflicting=set()
    for source,year,month_text,amount_text in declarations:
        key=NAMES[source];month=int(month_text);amount=number_value(amount_text)
        at=f'{year}-{month:02d}';error_key='grant:'+key+':'+at
        if not 1<=month<=12 or amount<0 or amount!=int(amount):
            errors[error_key]=SOURCES[key]+'의 교부 월·금액은 유효한 월과0원 이상 정수로 알려주세요. 이전 교부 조건으로 대신 계산하지 않습니다.';continue
        if (key,at) in seen and seen[key,at]!=amount:
            conflicting.add((key,at));errors[error_key]=SOURCES[key]+' 같은 월의 교부액이 두 금액입니다. 최종 적용할 월·금액 하나를 다시 알려주세요.';continue
        if (key,at) in conflicting:continue
        seen[key,at]=amount
        errors.pop(error_key,None)
        state['grants'].setdefault(key,{})[at]=int(amount)
        if basis.get(key)!='declared_total':
            state['amounts_krw'][key]=sum(state['grants'][key].values());basis[key]='sum_of_explicit_grants'
    expiry='('+NAME+r')\s*(?:은|는)?\s*(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(?:말|에)?\s*(?:잔액\s*)?(?:소멸|불용)'
    seen_expiry={};expiry_conflicts=set()
    for match in re.finditer(expiry,text):
        key=NAMES[match[1]];month=int(match[3]);value=f'{match[2]}-{month:02d}'
        if not 1<=month<=12:
            errors['expiry:'+key]=SOURCES[key]+' 소멸 월은1~12월로 알려주세요. 이전 소멸 조건으로 대신 계산하지 않습니다.';continue
        if key in seen_expiry and seen_expiry[key]!=value:expiry_conflicts.add(key)
        seen_expiry[key]=value
        if key in expiry_conflicts:
            errors['expiry:'+key]=SOURCES[key]+' 소멸 조건이 두 값입니다. 최종 소멸 월 또는 이월 조건 하나를 다시 알려주세요.';continue
        state['expiry'][key]=value;state.get('expiry_calendar',{}).pop(key,None);errors.pop('expiry:'+key,None)
    for match in re.finditer('('+NAME+r')\s*(?:은|는)?\s*(?:평가기간\s*)?전체\s*기간\s*이월\s*가능',text):
        key=NAMES[match[1]]
        if key in seen_expiry:
            errors['expiry:'+key]=SOURCES[key]+' 소멸과 전체 이월이 동시에 적혀 있습니다. 최종 적용할 조건 하나를 알려주세요.'
        else:
            state['expiry'][key]=None;state.get('expiry_calendar',{}).pop(key,None);errors.pop('expiry:'+key,None)
    from .pathway_financing import collect,issues as financing_issues
    collect(state,text)
    issues=r.setdefault('literal_issues',{})
    for key in list(issues):
        if key.startswith('source_funding:'):issues.pop(key)
    def issue(key,prompt):issues['source_funding:'+key]=dict(field='source_funding',prompt=prompt)
    for key,prompt in errors.items():issue('invalid:'+key,prompt)
    if not state['shares'] and state['mode'] not in ('independent','matching'):
        issue('mode','국비·구비가 정책별 의무 매칭인지, 각각 지출할 수 있는 독립 재원인지 알려주세요. 금액 비율을 의무 매칭으로 정하거나 두 재원을 합산해 대신 계산하지 않습니다.')
    if not state['amounts_krw']:
        issue('amounts','연말 집행 조건을 보존했습니다. 재원별 확정 금액과 교부 월·소멸 월을 알려주세요. “연말”을 계획 시작 후12개월로 자동 대체하지 않습니다.')
    issues.update({'source_funding:'+key:value for key,value in financing_issues(state).items()})
    for key,amount in state['amounts_krw'].items():
        name=SOURCES[key]
        if sum(state['grants'].get(key,{}).values())!=amount:
            issue('grant:'+key,name+f' 총액{amount:,.0f}원과 월별 교부액이 맞아야 합니다. 예: '+name+f'는2027년1월에{amount:,.0f}원 교부. 금액만으로 지급 가능 시점을 가정하지 않습니다.')
        if amount and key not in state['expiry']:
            issue('expiry:'+key,name+' 잔액의 소멸 월 또는 평가기간 이월 조건을 알려주세요. 예: '+name+'는2027년12월 잔액 소멸, 또는 '+name+'는전체 기간 이월 가능.')
    return r


from .pathway_cohorts import preserve_response


@preserve_response
def apply(request,draft,*,preview=False):
    state=draft.get('source_funding')
    if not state:return deepcopy(request)
    unresolved=[v for k,v in draft.get('literal_issues',{}).items() if k.startswith('source_funding:')]
    if unresolved:
        if preview:return deepcopy(request)
        raise ValueError(unresolved[0]['prompt'])
    if state.get('entry_issues'):raise ValueError(next(iter(state['entry_issues'].values())))
    from .pathway_financing import issues as financing_issues,build,requires_v4
    pending=financing_issues(state)
    if pending:raise ValueError('필수 매칭·집행 조건: '+next(iter(pending.values()))['prompt'])
    if state.get('mode') not in ('independent','matching'):
        raise ValueError('필수 매칭 비율을 확인하지 않은 재원은 독립 계정으로 계산하지 않습니다.')
    if state['shares'] and state.get('mode')!='matching':raise ValueError('필수 매칭 비율이 남아 있어 독립 계정으로 계산하지 않습니다.')
    from clicomap.planning.policy_pathways_v3 import promote
    from clicomap.planning.pathway_service import validate_request as validate
    from clicomap.planning.pathway_service import months
    from clicomap.planning.financing_contracts import is_payment_rule
    from .pathway_source_state import reconcile,expiry_dates
    r,state=reconcile(request,state)
    previous=r['provenance'].get('conversation_source_funding')
    pay_rules=[rule for rule in r.get('financing',{}).get('matching',[]) if is_payment_rule(rule)]
    if previous==state and (r.get('schema')==4 or r.get('schema')==3 and not requires_v4(state)):
        if r['schema']==4:
            expected=build(r,state,existing=True)
            expected['financing']['matching'].extend(pay_rules)
            if expected['financing']!=r['financing']:raise ValueError('대화에서 확인한 매칭·집행 조건과 현재 입력이 다릅니다. 기존 조건을 임의로 대체하지 않습니다.')
        return validate(r)
    if r.get('rules') or r['frozen_months']:
        raise ValueError('성과 규칙·확정 지급이 있는 계획의 재원 출처를 대화로 다시 배정하지 않습니다. 계정별 규칙·실제 지급을 함께 확인해야 합니다.')
    if (r.get('schema') in (3,4) and any(f['id']!='shared' for f in r['funds']) and previous is None):
        raise ValueError('기존 재원 계정이 있습니다. 출처별 금액을 새 계정으로 중복 배정하지 않습니다.')
    if r.get('schema')==4:
        if previous is None:raise ValueError('기존 매칭·집행 계약을 대화로 자동 대체하지 않습니다.')
        from clicomap.planning.financing_contracts import legacy
        r=legacy(r)
    r=promote(r);clock=months(r['start'],r['months']);funds=[]
    for key,amount in state['amounts_krw'].items():
        grant=state['grants'].get(key,{})
        if sum(grant.values())!=amount or any(at not in clock for at in grant):
            raise ValueError(SOURCES[key]+'의 교부액과 평가 기간을 확인하세요.')
        expiry=expiry_dates(state,key,clock)
        eligible=state.get('eligibility',{}).get(key)
        if eligible is None and len(r['policies'])==1:eligible=r['policies'][0]['id']
        if eligible is None:
            raise ValueError(SOURCES[key]+'가 어느 후보에 사용 가능한지 알려주세요. 예: '+SOURCES[key]+'는모든 후보에 사용 가능, 또는 '+SOURCES[key]+'는보일러에만 사용 가능. 독립 재원을 모든 정책에 사용 가능하다고 자동 확대하지 않습니다.')
        if eligible!='all' and eligible not in {p['id'] for p in r['policies']}:raise ValueError(SOURCES[key]+'의 사용 가능한 정책이 현재 후보에 없습니다.')
        funds.append(dict(id='source_'+key,name=SOURCES[key],policy=None if eligible=='all' else eligible,grants_krw=[grant.get(at,0) for at in clock],
                          fixed_payments_krw=[None]*r['months'],expiry_months=[clock.index(at) for at in expiry],
                          basis='사용자가 제시한 재원·교부·소멸 조건 · 실제 회계 관측 아님' if requires_v4(state) else '사용자가 제시한 독립 재원·교부·소멸 조건 · 실제 회계 관측이나 매칭 의무 충족 판정 아님'))
    if [sum(f['grants_krw'][t] for f in funds) for t in range(r['months'])]!=r['budget_krw']:
        raise ValueError('출처별 월 교부액 합계와 계획의 월별 총예산이 다릅니다. 추가 수입으로 더하거나 교부 월을 자동 이동하지 않습니다.')
    r['funds']=funds
    if requires_v4(state) or pay_rules:
        r=build(r,state)
        finance=r['financing']
        for rule in pay_rules:
            for fid,share in rule['shares'].items():
                if fid not in finance['eligibility'] or share and (
                        not set(rule['policies'])<=set(finance['eligibility'][fid])
                        or not set(rule['components'])<=set(finance['eligible_components'][fid])):
                    raise ValueError('새 재원 조건의 사용 범위가 기존 비용별 지급처와 충돌합니다. 먼저 해당 정책·비용의 지급처를 확인해 주세요.')
        finance['matching'].extend(pay_rules)
    r['provenance']['conversation_source_funding']=deepcopy(state)
    note='출처별 교부·소멸·비용별 사용 범위와 매칭·최소 집행액을 명시한 사용자 시나리오입니다. 실제 회계 집행이나 관측 정책효과의 검증이 아닙니다.' if requires_v4(state) else '출처별 재원을 독립 지출 가능 계정으로 명시한 사용자 시나리오입니다. 교부·소멸 월은 입력값이며 필수 매칭 비율은 없다고 제시했습니다.'
    assumptions=r['provenance'].setdefault('conversation_assumptions',[])
    if note not in assumptions:assumptions.append(note)
    return validate(r)
