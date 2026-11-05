"""Review funding amendments without losing the last calculated policy plan."""
from copy import deepcopy
import re

from .pathway_financing import is_update

CANCEL='재원 변경 취소'


def try_respond(state,text):
    fields=(state or {}).get('fields',{});request=fields.get('pathway_request');pending=fields.get('pending_source_funding')
    if text.strip()==CANCEL and not pending:return None
    if not request or re.search(r'새\s*질문|처음부터',text) or not (pending or is_update(text)):return None
    from .pathway_conversation import calculate
    from .pathway_source_funds import merge
    s=deepcopy(state);context=(s.get('result') or {}).get('observation_context')
    if context is None:
        context=next((x['result'].get('observation_context') for x in reversed(s.get('history',[])) if x['result'].get('adapter_request',{}).get('fields',{}).get('pathway_request')==request),None)
    backup=deepcopy(pending['draft'] if pending else fields.get('pathway_draft',{}))
    if pending and text.strip()==CANCEL:
        s['fields']['pathway_draft']=backup;s['fields'].pop('pending_source_funding',None)
        s=calculate(s,request,context);s['messages'][-2]['content']=text
        s['messages'][-1]['content']='미확인 재원 변경을 취소하고 마지막 계산 조건으로 돌아왔습니다.\n\n'+s['result']['summary'];return s
    if state.get('result'):s['history']=(s.get('history',[])+[dict(revision=s['revision'],result=state['result'])])[-10:]
    s['result']=None
    try:
        if any(fields.get(k) for k in ('pending_fiscal','pending_funds','pending_pathway_edit')):
            raise ValueError('다른 미확인 변경이 남아 있습니다. 해당 변경을 확인하거나 취소한 뒤 재원 조건을 알려주세요.')
        if re.search(r'효과\s*(?:지연|시차)|시간상수|가동률|참여율|고정\s*관리비|설치\s*(?:중단|재개)|첫\s*해|둘째\s*해',text):
            raise ValueError('재원 조건과 정책·예산 변경이 함께 있습니다. 재원 변경을 취소한 뒤 각각 알려주세요. 다른 조건을 생략해 계산하지 않았습니다.')
        draft=merge(fields.get('pathway_draft',{}),text) if is_update(text) else deepcopy(fields.get('pathway_draft',{}))
        s['fields']['pathway_draft']=draft
        unresolved=draft.get('literal_issues',{})
        if unresolved:raise ValueError(next(iter(unresolved.values()))['prompt'])
        if not is_update(text):raise ValueError((state.get('clarification') or {}).get('prompt','확인할 재원 조건을 이어서 알려주세요.'))
        s['fields'].pop('pending_source_funding',None)
        s['question']=(s.get('question','')+'\n'+text)[-4000:];s=calculate(s,request,context)
    except ValueError as error:
        s['revision']+=1;s['fields']['pending_source_funding']=dict(draft=backup)
        first=next(iter(s['fields'].get('pathway_draft',{}).get('literal_issues',{}).values()),{})
        s['clarification']=dict(prompt=str(error),choices=[*first.get('choices',[]),CANCEL],reason='비율과 교부액·사용 기한·실제 지급 하한을 모두 확인해야 같은 조건의 대안입니다.')
        s['messages'].extend([dict(role='user',content=text),dict(role='assistant',content=str(error))]);return s
    s['messages'][-2]['content']=text;s['messages'][-1]['content']='명시한 재원·매칭·최소 집행 조건으로 다시 계산했습니다. 부족한 경우에는 원래 조건의 부족액을 표시합니다.\n\n'+s['result']['summary']
    return s
