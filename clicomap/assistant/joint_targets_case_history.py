"""Use an excluded alternative from its original calculation revision."""

import re

from clicomap.planning.joint_targets import basis_changes,budget_case_fields,candidate_cost_field
from clicomap.reporting.joint_targets import KIND,n,validate_result

from .conversation_state import retain_turn
from .grounded_reply import choice_position
from .joint_targets_case_edits import _ANSWER_ORDINAL,_ANSWER_VALUE,_DESIGNATOR,_ENDING,_ORDINAL,_REFERENCE,_positions
from .joint_targets_case_review import _BASELINE,_EDIT,describe_differences
from .joint_targets_intake import _MONEY,_money
from .provider import ProviderError
from .source_selection import select


_OLD=re.compile(rf'(?:빼기\s*전|(?:제외|삭제)(?:하기|되기)?\s*전)\s*(?P<before>{_ORDINAL})\s*안'
                rf'|(?:삭제한|제외한|빼\s*놓은|뺀)\s*(?:(?P<removed>{_ORDINAL})\s*)?안')
_RESTORE=re.compile(rf'^\s*(?:을|를|은|는)?\s*(?:(?:현재\s*비교에|새\s*안으로|그대로)\s*)*'
                    rf'(?:(?:복원(?:해)?|되돌려|다시\s*(?:넣어|추가(?:해)?|살려))'
                    rf'|(?:복원해서|다시\s*(?:넣어서|추가해서))\s*(?:(?:현재\s*안들과|함께|나란히|다시)\s*)*비교(?:해)?){_ENDING}')
_RESTORE_ACTION=re.compile(r'복원|되돌|다시\s*(?:넣|추가|살려)')
_DIFFERENCE=re.compile(r'차이|달라|비교(?:해|하면)|다른\s*(?:조건|결과)')
_ACTION=re.compile(r'복원|되돌|다시\s*(?:넣|추가|살려)|차이|달라|비교(?:해|하면)')
_STOP=re.compile(r'(?:(?:이번|방금)\s*)?(?:(?:복원|비교|추가)(?:을|은)?\s*)?취소(?:해\s*줘|할게요)?[.!?]?')
_COST_NAMES={'current':'현재 공통 단가','historical':'기록 단가'}
_BASIS=r'(?P<current>(?:현재|지금)\s*(?:의\s*)?(?:공통\s*)?단가)|(?P<historical>(?:기록(?:의|에\s*남은)?|당시|제외\s*전|이전)\s*단가)'
_BASIS_REPLY=re.compile(rf'\s*(?:{_BASIS})\s*(?:(?:으)?로(?:요|\s*해\s*줘)?|요|입니다|이에요)?\s*[.!?]*')
_BASIS_TERM=re.compile(rf'(?:{_BASIS})\s*(?:(?:으)?로(?:\s*(?:하고|적용해서|맞춰서))?|(?:을|를)\s*(?:적용해서|써서))')
_BUDGET_TERM=re.compile(rf'(?:(?:새\s*)?예산(?:\s*한도)?\s*(?:은|는|만|을|를)?\s*)?{_MONEY}\s*'
                        rf'(?:이내|이하|한도로)?\s*(?:(?:으)?로)?\s*(?:바꿔서|바꾸고|맞춰서|맞추고|조정해서|하고)?')
_TERM_JOIN=re.compile(r'\s*(?:(?:,|그리고\s+|및\s+|새\s*안으로\s*)\s*)*')


def _restore_terms(tail):
    if _RESTORE.fullmatch(tail):
        return {}
    action=next((match for match in _RESTORE_ACTION.finditer(tail) if _RESTORE.fullmatch(tail[match.start():])),None)
    if not action:
        return None
    prefix=re.sub(r'^\s*(?:을|를|은|는)?\s*','',tail[:action.start()],count=1)
    terms={}
    while prefix:=prefix[_TERM_JOIN.match(prefix).end():]:
        basis=_BASIS_TERM.match(prefix)
        match=basis or _BUDGET_TERM.match(prefix)
        if not match:
            return None
        key='cost_basis' if basis else 'budget'
        value=('current' if basis['current'] else 'historical') if basis else _money(match)
        if key in terms:
            return None
        terms[key]=dict(value=value,quote=match[0].strip())
        prefix=prefix[match.end():]
    return terms or None


def excluded_cases(state):
    """Read the pointer, or recover it from the last exclusion in older sessions."""
    if context:=state.get('joint_case_history'):
        return context
    removed=sorted({int(row['key'].split(':')[1]) for row in (state.get('extraction') or {}).get('scope_changes',())
                    if row.get('slot')=='remove'})
    if removed and state.get('history'):
        entry=state['history'][-1]
        result=entry['result']
        fields=result.get('adapter_request',{}).get('fields',{})
        if result.get('kind')==KIND and max(removed)<=len(fields.get('budget_cases',())):
            return dict(seal=result['seal'],revision=entry['revision'],positions=removed,restored=[])
    return None


def _option(positions,quote):
    return dict(positions=list(positions),quote=quote)


def prepare(previous,text,config):
    """Return a read-only answer or a grounded restore item for the normal calculator."""
    alias=_OLD.search(text)
    current=previous.get('result') or {}
    pending=previous.get('joint_case_history_draft') or {}
    if pending.get('current_seal')!=current.get('seal'):
        pending={}
    reply=(_ANSWER_ORDINAL.fullmatch(text) or _ANSWER_VALUE.fullmatch(text)) if pending and not alias else None
    price_reply=_BASIS_REPLY.fullmatch(text) if pending.get('focus')=='cost_basis' and not alias else None
    if pending and _STOP.fullmatch(text):
        answer=retain_turn(previous,text,'제외한 안 확인을 취소했어요. 현재 계산을 그대로 열 수 있어요.')
        answer.pop('joint_case_history_draft',None)
        answer['clarification']=pending.get('prior_clarification')
        return dict(answer=answer)
    if not (reply or price_reply or alias and _ACTION.search(text,alias.end())):
        return None
    if not current or current['adapter_request']['fields']!=previous['fields']:
        return dict(answer=retain_turn(previous,text,'현재 비교의 계산이 확정되면 기록의 안과 연결할 수 있어요.'))
    if any(previous.get(key) for key in ('joint_input_draft','joint_decision_input','joint_case_draft','joint_case_review')):
        return dict(answer=retain_turn(previous,text,'앞서 확인 중인 조건을 먼저 마친 뒤 제외한 안을 연결해 주세요.'))
    context=excluded_cases(previous) or {}
    archived=next((entry['result'] for entry in previous['history'] if entry['revision']==context.get('revision')
                   and entry['result'].get('seal')==context.get('seal')),None)
    if not archived or archived.get('kind')!=KIND:
        return dict(answer=retain_turn(previous,text,'제외 전 분석 기록을 자동으로 찾지 못했어요. 현재 비교는 보관했습니다.'))
    try:
        validate_result(archived)
    except (ValueError,KeyError,TypeError):
        return dict(answer=retain_turn(previous,text,'제외 전 기록의 계산 조건을 확인하지 못했어요. 현재 비교는 보관했습니다.'))
    old_fields=archived['adapter_request']['fields']
    active_fields=current['adapter_request']['fields']
    budgets={'historical':old_fields['budget_cases'],'current':active_fields.get('budget_cases',[active_fields['budget']])}

    def hold(prompt,choices=()):
        answer=retain_turn(previous,text,prompt)
        answer['joint_case_history']=context
        answer['joint_case_history_draft']={**draft,'prompt':prompt,'choices':list(choices)}
        answer['clarification']=dict(prompt=prompt,choices=list(choices),reason='기록의 안과 현재 안을 구분해 확인합니다.')
        return dict(answer=answer)

    if alias:
        tail=text[alias.end():]
        terms=_restore_terms(tail)
        restoring=terms is not None
        if not restoring and (not _DIFFERENCE.search(tail) or _EDIT.search(tail) or _RESTORE_ACTION.search(tail)):
            return dict(answer=retain_turn(previous,text,'제외한 안의 이전 조건을 추가하려면 “제외한 안을 다시 넣어줘”라고 적어 주세요. 현재 비교를 보관했습니다.'))
        positions=[position for position in context['positions'] if not restoring or position not in context.get('restored',())]
        if not positions:
            return dict(answer=retain_turn(previous,text,'이 제외 기록의 안은 현재 비교에 이미 추가했습니다.'))
        if named:=alias['before'] or alias['removed']:
            selected=_positions(_DESIGNATOR.fullmatch(named),budgets['historical'])
            if len(selected)!=1 or selected[0] not in positions:
                return dict(answer=retain_turn(previous,text,'이전 비교에서 제외한 안은 '+', '.join(f'{i}번 안' for i in positions)+'입니다. 그중 번호를 알려주세요.'))
            positions=selected
        targets={'historical':_option(positions,alias[0])}
        historical_first=False
        if not restoring:
            refs=[match for match in _REFERENCE.finditer(text) if match.end()<=alias.start() or match.start()>=alias.end()]
            if len(refs)>1:
                return dict(answer=retain_turn(previous,text,'제외한 안과 대조할 현재 안의 번호를 하나만 알려주세요.'))
            ref=refs[0] if refs else None
            if ref:
                historical_first=bool(_BASELINE.match(text,alias.end()) or (alias.start()<ref.start() and not _BASELINE.match(text,ref.end())))
            options=_positions(ref,budgets['current']) if ref else []
            targets['current']=_option(options or range(1,len(budgets['current'])+1),ref[0] if ref else '현재 안')
            if not ref and '현재 안' not in text:
                targets['current']['quote']=alias[0]
        draft=dict(current_seal=current['seal'],source_seal=archived['seal'],source=text,targets=targets,restoring=restoring,terms=terms or {},
                   historical_first=historical_first,prior_clarification=pending.get('prior_clarification',previous.get('clarification')))
    else:
        if pending['source_seal']!=archived['seal']:
            return None
        draft={**pending,'source':pending['source']+'\n확인 답변: '+text,'targets':{k:dict(v) for k,v in pending['targets'].items()}}
        name=draft['focus']
        if name=='cost_basis':
            if price_reply:
                choice='current' if price_reply['current'] else 'historical'
            else:
                choice=dict(enumerate(_COST_NAMES,1)).get(choice_position(text))
            if choice is None:
                return hold(pending['prompt'],pending['choices'])
            draft['terms']={**pending.get('terms',{}),'cost_basis':dict(value=choice,quote=text)}
        else:
            row=draft['targets'][name]
            choice=_positions(reply,budgets[name])
            if len(choice)!=1 or choice[0] not in row['positions']:
                return hold(pending['prompt'],pending['choices'])
            row.update(positions=choice,scope_quote=text)
    for name,row in draft['targets'].items():
        if len(row['positions'])!=1:
            prefix='제외 전' if name=='historical' else '현재'
            choices=[f'{i}번 안 · {n(budgets[name][i-1])}원' for i in row['positions']]
            draft['focus']=name
            return hold(f'{prefix} 비교에서 어느 안을 연결할까요? '+', '.join(choices),choices)
    items={f'case_history:{name}':dict(key=f'case_history:{name}',label='제외 전 비교안 번호' if name=='historical' else '현재 비교안 번호',
                                          value=row['positions'][0],quote=row['quote'],
                                          **({'scope_quote':row['scope_quote']} if 'scope_quote' in row else {}))
           for name,row in draft['targets'].items()}
    position=items['case_history:historical']['value']
    before=budget_case_fields(old_fields,position)
    if draft['restoring']:
        terms=draft.get('terms',{})
        prices=basis_changes(active_fields,before)
        budgets_full=len(budgets['current'])>=3
        if prices and all(candidate_cost_field(key) for key in prices) and 'cost_basis' not in terms and not budgets_full:
            draft['focus']='cost_basis'
            changes=' · '.join(f'{key.split(":")[1]} {n(was)}원 → {n(now)}원' for key,(was,now) in prices.items())
            return hold(f'제외 전과 현재의 공통 계산 조건이 달라요. {changes}. 가져올 안에 어느 단가를 적용할까요?',_COST_NAMES.values())
        for key,field in terms.items():
            path=f'case_history:{key}'
            items[path]=dict(key=path,label='가져올 안의 예산' if key=='budget' else '가져올 안의 단가 기준',**field)
        return dict(items=items,source=draft['source'],restore=dict(fields=before,position=position,context=context,
                    **{key:row['value'] for key,row in terms.items()}))
    active=items['case_history:current']['value']
    after=budget_case_fields(active_fields,active) if 'budget_cases' in active_fields else active_fields
    sides=[(f'제외 전 {position}번 안 {n(before["budget"])}원',before,(archived['document']['work'],position)),
           (f'현재 {active}번 안 {n(after["budget"])}원',after,(current['document']['work'],active if 'budget_cases' in active_fields else None))]
    if not draft['historical_first']:
        sides.reverse()
    try:
        selected=select(draft['source'],list(items.values()),'현재 비교안 번호와 제외 전 기록의 비교안 번호를 각각 확인하세요.',config) if config else []
    except ProviderError as error:
        answer=retain_turn(previous,text,'AI가 비교 대상을 확인하지 못했습니다. 현재 계산을 보관했어요.')
        answer['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
        return dict(answer=answer)
    title=' → '.join(side[0] for side in sides)
    body=describe_differences(title,sides[0][1],sides[1][1],[side[2] for side in sides])
    answer=retain_turn(previous,text,body)
    answer.pop('joint_case_history_draft',None)
    answer['joint_case_history']=context
    answer['clarification']=draft.get('prior_clarification')
    if selected:
        values={row['key']:row['value'] for row in selected}
        answer['extraction'].update(interpreter='compatible_llm',ai_updates=values,applied_fields=values)
    return dict(answer=answer)
