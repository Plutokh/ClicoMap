"""Explain differences between two existing portfolio cases."""

import re

from clicomap.planning.joint_targets import CASE_LIMITS,SCOPES,basis_changes,budget_case_fields,candidate_cost_field,shared_case_basis
from clicomap.reporting.joint_targets import case_index,n,plan_status

from .conversation_state import retain_turn
from .joint_targets_case_edits import _ANSWER_ORDINAL,_ANSWER_VALUE,_REFERENCE,_positions
from .joint_targets_intake import decision_label
from .provider import ProviderError
from .source_selection import select


_REVIEW=re.compile(r'차이|달라졌|달라진|달라지|무엇이\s*다르|뭐가\s*다르|바뀐\s*(?:조건|항목|결과)')
_EDIT=re.compile(r'바꿔|바꾸고|수정해|제외해|빼줘|지워|삭제|복사|복제|취소|설정해')
_CANCEL=re.compile(r'(?:비교\s*)?취소(?:해\s*줘|할게요|할래요)?[.!?]?')
_BASELINE=re.compile(r'\s*(?:을|를)?\s*(?:기준(?:으로|\s*삼아)|보다|대비)')


def _conditions(before,after):
    def display(value,unit,empty):
        return empty if value is None else n(value)+unit

    labels={'budget':('예산 한도','원','미지정'), 'budget_min':('최소 지출','원','하한 없음'),
            **{key:(label+' 상한','곳','상한 없음') for key,label in CASE_LIMITS.items()}}
    rows=[f'{label} · {display(before.get(key),unit,empty)} → {display(after.get(key),unit,empty)}'
          for key,(label,unit,empty) in labels.items() if before.get(key)!=after.get(key)]
    before_goal,after_goal=[fields.get('decision','min_cost') for fields in (before,after)]
    if before_goal!=after_goal:
        rows.append(f'비교 기준 · {decision_label(before_goal)} → {decision_label(after_goal)}')
    for key in dict.fromkeys([*before,*after]):
        if key.startswith('target:') and before.get(key)!=after.get(key):
            old,new=(display(fields.get(key),'kg','하한 없음') for fields in (before,after))
            rows.append(f'{key[7:]} 최소 감축 · {old} → {new}')
    if before.get('years')!=after.get('years'):
        rows.append(f'평가 기간 · {n(before.get("years"))}년 → {n(after.get("years"))}년')
    if before.get('scope')!=after.get('scope'):
        rows.append(f'비용 범위 · {SCOPES.get(before.get("scope"),"미지정")} → {SCOPES.get(after.get("scope"),"미지정")}')
    changed=basis_changes(after,before)
    prices={key:values for key,values in changed.items() if candidate_cost_field(key)}
    for key,(old,new) in prices.items():
        rows.append(f'{key.split(":")[1]} 단가 · {display(old,"원","자료 미확보")} → {display(new,"원","자료 미확보")}')
    if changed.keys()-prices.keys()-{'years','scope','budget_min'}:
        rows.append('지역·후보·계수·근거 등 공통 계산 입력이 달라졌습니다.')
    return rows


def _outcomes(entries,*,comparable):
    def by_criterion(work,position):
        return {('최소 비용' if plan['criterion'].endswith('최소 비용') else plan['primary']+' 감축 최대'):plan
                for plan in work['plans'] if case_index(work,plan)==position}

    sides=[(work,by_criterion(work,position)) for work,position in entries]
    rows=[]
    for name in dict.fromkeys([*sides[0][1],*sides[1][1]]):
        currency=name=='최소 비용'
        unit='원' if currency else 'kg'
        cells=[]
        values=[]
        for work,side in sides:
            plan=side.get(name)
            if not plan or not plan['feasible']:
                cells.append(plan_status(plan,work) if plan else '해당 기준 미요청')
                values.append(None)
            else:
                value=plan['cost'] if currency else plan['totals'][plan['primary']]
                values.append(value)
                cells.append(n(value)+unit if value is not None else '자료 미확보')
        note=''
        if comparable and None not in values:
            delta=values[1]-values[0]
            note=f' ({"+" if delta>0 else ""}{n(delta)}{unit})'
        rows.append(f'{name} · {cells[0]} → {cells[1]}{note}')
    return rows


def describe_differences(title,before,after,entries):
    conditions=_conditions(before,after)
    comparable=shared_case_basis(before)==shared_case_basis(after)
    outcomes=_outcomes(entries,comparable=comparable)
    body=f'**{title}**'
    body+='\n\n**달라진 조건**\n'+('\n'.join('- '+line for line in conditions) or '두 안에 같은 조건이 적용됐습니다.')
    if outcomes:
        body+='\n\n**계산 결과**\n'+'\n'.join('- '+line for line in outcomes)
        if not comparable:
            body+='\n\n각 기록에 적용된 기간·비용·후보 조건을 기준으로 계산값을 표시했습니다.'
    return body


def respond(previous,text,config):
    """Keep the current calculation while assigning both references to saved cases."""
    result=previous.get('result') or {}
    budgets=previous['fields'].get('budget_cases')
    if not budgets or 'seal' not in result or result['adapter_request']['fields']!=previous['fields']:
        return None
    pending=previous.get('joint_case_review') or {}
    if pending.get('seal')!=result['seal']:
        pending={}
    if pending and _CANCEL.fullmatch(text):
        answer=retain_turn(previous,text,'차이 확인을 취소했어요. 현재 계산은 기록에서 열 수 있어요.')
        answer.pop('joint_case_review',None)
        answer['clarification']=pending.get('prior_clarification')
        return answer
    refs=list(_REFERENCE.finditer(text)) if _REVIEW.search(text) and not _EDIT.search(text) else []
    reply=(_ANSWER_ORDINAL.fullmatch(text) or _ANSWER_VALUE.fullmatch(text)) if pending and not refs else None
    if len(refs)!=2 and not reply:
        return None

    def hold(prompt,choices=()):
        answer=retain_turn(previous,text,prompt)
        answer['joint_case_review']={**review,'prompt':prompt,'choices':list(choices)}
        answer['clarification']=dict(prompt=prompt,choices=list(choices),reason='현재 계산을 보관하고 비교할 안을 확인합니다.')
        return answer

    if refs:
        if _BASELINE.match(text,refs[1].end()) and not _BASELINE.match(text,refs[0].end()):
            refs.reverse()
        review=dict(seal=result['seal'],source=text,refs=[dict(quote=match[0],options=_positions(match,budgets) or list(range(1,len(budgets)+1)))
                                                        for match in refs],prior_clarification=pending.get('prior_clarification',previous.get('clarification')))
    else:
        review={**pending,'source':pending['source']+'\n확인 답변: '+text,'refs':[dict(row) for row in pending['refs']]}
        row=review['refs'][review['focus']]
        choice=_positions(reply,budgets)
        if len(choice)!=1 or choice[0] not in row['options']:
            return hold(pending['prompt'],pending['choices'])
        row.update(options=choice,scope_quote=text)
    for index,row in enumerate(review['refs']):
        if len(row['options'])!=1:
            if any(previous.get(key) for key in ('joint_input_draft','joint_decision_input','joint_case_draft')):
                return retain_turn(previous,text,'앞서 확인 중인 조건을 먼저 마친 뒤 비교안의 차이를 물어봐 주세요.')
            labels=[f'{position}번 안 · {n(budgets[position-1])}원' for position in row['options']]
            review['focus']=index
            role='기준으로 삼을' if index==0 else '차이를 볼'
            return hold(f'{role} 안을 알려주세요. '+', '.join(labels),labels)
    left,right=(row['options'][0] for row in review['refs'])
    if left==right:
        answer=retain_turn(previous,text,'같은 안을 가리키고 있어요. 서로 다른 두 안의 번호를 알려주세요.')
        answer.pop('joint_case_review',None)
        answer['clarification']=review.get('prior_clarification')
        return answer
    items=[dict(key=key,label=label,value=row['options'][0],quote=row['quote'],
                **({'scope_quote':row['scope_quote']} if 'scope_quote' in row else {}))
           for key,label,row in zip(('case_review:baseline','case_review:alternative'),('기준 비교안 번호','대조할 비교안 번호'),review['refs'],strict=True)]
    try:
        selected=select(review['source'],items,'원문에서 차이를 확인할 기준 안과 대조할 안의 번호를 확인하세요.',config) if config else []
    except ProviderError as error:
        answer=retain_turn(previous,text,'AI가 비교 대상을 확인하지 못했습니다. 현재 계산을 보관했어요.')
        answer['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
        return answer
    before,after=(budget_case_fields(previous['fields'],position) for position in (left,right))
    title=f'{left}번 안 {n(before["budget"])}원 → {right}번 안 {n(after["budget"])}원'
    work=result['document']['work']
    body=describe_differences(title,before,after,((work,left),(work,right)))
    answer=retain_turn(previous,text,body)
    answer.pop('joint_case_review',None)
    answer['clarification']=review.get('prior_clarification')
    if selected:
        values={row['key']:row['value'] for row in selected}
        answer['extraction'].update(interpreter='compatible_llm',ai_updates=values,applied_fields=values)
    return answer
