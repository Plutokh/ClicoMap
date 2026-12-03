"""Reconcile explicit plan edits and source amendments against their shared base."""
from copy import deepcopy


def expiry_dates(state,key,clock):
    calendars=state.get('expiry_calendar',{})
    if key in calendars:
        dates=calendars[key]
        if (not isinstance(dates,list) or any(d not in clock for d in dates)
                or dates!=sorted(set(dates)) or state['expiry'][key]!=(dates[-1] if dates else None)):
            raise ValueError('재원의 소멸 달력과 마지막 소멸 월이 다릅니다. 적용 월을 다시 확인해 주세요.')
        return tuple(dates)
    if key not in state['expiry'] and state['amounts_krw'].get(key)==0:
        return ()
    end=state['expiry'][key]
    if end is not None and end not in clock:raise ValueError('재원 소멸 월이 평가 기간 밖입니다.')
    return () if end is None else (end,)


def declared_account(state,key,clock,pids):
    grants=state['grants'].get(key,{})
    if any(d not in clock for d in grants):raise ValueError('재원 교부 일정이 평가 기간 밖입니다. 날짜를 자동 이동하지 않습니다.')
    values=tuple(grants.get(at,0) for at in clock)
    if sum(values)!=state['amounts_krw'][key]:raise ValueError('재원 총액과 월별 교부액이 다릅니다.')
    policy=state.get('eligibility',{}).get(key)
    if policy is None and len(pids)==1:policy=pids[0]
    return dict(grants=values,amount=sum(values),expiry=expiry_dates(state,key,clock),policy=policy)


def _assign(state,key,field,value,clock):
    if field=='grants':state['grants'][key]={at:amount for at,amount in zip(clock,value) if amount}
    elif field=='amount':
        state['amounts_krw'][key]=value
        state.setdefault('amount_basis',{})[key]='confirmed_plan_account'
    elif field=='policy':state.setdefault('eligibility',{})[key]=value
    elif field=='expiry':
        state['expiry'][key]=value[-1] if value else None
        if len(value)>1:state.setdefault('expiry_calendar',{})[key]=list(value)
        else:state.get('expiry_calendar',{}).pop(key,None)
        if not state.get('expiry_calendar'):state.pop('expiry_calendar',None)


def reconcile(request,proposed):
    """Only inherit unopposed, validated account edits; never choose a conflict."""
    from clicomap.planning.pathway_service import months,validate_request
    r=deepcopy(request);desired=deepcopy(proposed)
    snapshot=r['provenance'].get('conversation_source_funding')
    if snapshot is None:return r,desired
    if r.get('schema') not in (3,4):raise ValueError('재원 계정 버전과 저장한 출처 조건을 확인하세요.')
    r=validate_request(r);clock=months(r['start'],r['months']);pids=[p['id'] for p in r['policies']]
    native={f['id']:f for f in r['funds']};keys=set(snapshot['amounts_krw'])
    if set(native)!={'source_'+key for key in keys}:
        raise ValueError('계정의 추가·삭제와 출처별 재원 변경이 함께 있습니다. 계정을 합치거나 빠뜨리지 않고 새 재원 구성을 확인해야 합니다.')
    anchor=deepcopy(snapshot);changes=[]
    for key in sorted(keys):
        base=declared_account(snapshot,key,clock,pids);fund=native['source_'+key]
        actual=dict(grants=tuple(fund['grants_krw']),amount=sum(fund['grants_krw']),
          expiry=tuple(clock[i] for i in sorted(fund['expiry_months'])),policy=fund['policy'] or 'all')
        if key not in desired['amounts_krw']:raise ValueError('기존 출처 재원이 새 조건에서 빠졌습니다. 계정을 자동 삭제하지 않습니다.')
        incoming=declared_account(desired,key,clock,pids)
        for field in base:
            if actual[field]==base[field]:continue
            if incoming[field] not in (base[field],actual[field]):
                raise ValueError('실행계획의 재원 변경과 대화의 새 조건이 충돌합니다. 교부액·소멸 월·사용 범위의 최종 값 하나를 확인해 주세요.')
            frozen=r['frozen_months']
            if frozen and (field=='policy' or field=='grants' and actual[field][:frozen]!=base[field][:frozen]
                    or field=='expiry' and [d for d in actual[field] if clock.index(d)<frozen]!=[d for d in base[field] if clock.index(d)<frozen]):
                raise ValueError('확정된 과거의 재원 교부·소멸·사용 범위를 다시 배정하지 않습니다.')
            _assign(anchor,key,field,actual[field],clock)
            if incoming[field]==base[field]:_assign(desired,key,field,actual[field],clock)
            prior=list(base[field]) if isinstance(base[field],tuple) else base[field]
            current=list(actual[field]) if isinstance(actual[field],tuple) else actual[field]
            changes.append(dict(source=key,field=field,before=prior,confirmed_plan=current))
    if changes:
        provenance=r['provenance']
        provenance.setdefault('conversation_source_funding_initial',deepcopy(snapshot))
        provenance['conversation_source_funding']=anchor
        events=provenance.setdefault('conversation_source_reconciliations',[])
        events.append(dict(changes=changes,basis='명시한 실행계획 계정값과 기존 출처 조건의 차이 반영 · 교부 실적 관측 아님'))
    return r,desired
