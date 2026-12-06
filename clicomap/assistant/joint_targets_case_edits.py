"""Bind a follow-up to the specific budget case it refers to."""

import re

from clicomap.planning.joint_targets import CASE_LIMITS, CASE_PREFIX
from clicomap.reporting.joint_targets import n

from .grounded_reply import choice_position
from .joint_targets_intake import (_COUNT, _EFFECT, _MONEY, _RELEASE_TARGET, _SPEC, _TARGET_NAME, _count,
                                   _decision, _kg, _money, confirmation_boundaries, decision_label, extract)


_ORDINALS={'첫':1,'두':2,'세':3,'첫째':1,'둘째':2,'셋째':3}
_ORDINAL=r'(?:[1-9]\d*\s*(?:번(?:째)?|번째)|(?:첫|두|세)\s*번\s*째|첫째|둘째|셋째|첫)'
_CASE_VALUE=_MONEY.replace('일\\s*때','안|케이스|시나리오|일\\s*때')
_BUDGET_NAME=r'(?:예산(?:\s*한도)?\s*(?:은|는|을|를|만|도)?\s*)?'
_REFERENCE=re.compile(rf'(?<![가-힣\d])(?:(?P<ordinal>{_ORDINAL})\s*(?:예산\s*)?|'
                      rf'{_BUDGET_NAME}{_CASE_VALUE}\s*|(?P<unclear>그|이|저|한쪽|다른|해당)\s*)'
                      r'(?:비교\s*안|안|경우|시나리오|케이스)(?=$|[\s.!?,]|만|은|는|의|을|를|에|으로|와|과|이|가|보다|대비)')
_ANSWER_ORDINAL=re.compile(rf'(?P<ordinal>{_ORDINAL})\s*(?:안)?\s*(?:·\s*{_CASE_VALUE})?\s*(?:입니다|이에요|이요|요|으로요|으로)?[.?!]?')
_ANSWER_VALUE=re.compile(rf'{_BUDGET_NAME}{_CASE_VALUE}\s*(?:안)?\s*(?:입니다|이에요|이요|요|으로요|으로)?[.?!]?')
_KEEP=re.compile(r'^(?:(?:기존|이전|현재|원래)\s*(?:(?:기준|목표|조건|방식|예산)(?:은|을)?\s*)?)?'
                 r'(?:그대로|동일하게|유지)(?:\s*(?:유지|하고|해|두고|둬|둘게|요|주세요))*[.?!]*$'
                 r'|^(?:기존|이전|현재|원래)\s*(?:기준|목표|조건|방식)(?:으로|로)\s*(?:비교|계산|유지)(?:해\s*(?:줘|주세요))?[.?!]*$')
_COMMON=re.compile(r'^(?:공통(?:\s*조건)?|(?:모든|두|세)\s*(?:예산\s*)?(?:안|경우))(?:은|는|의|에|도)?\s*')
_LEAD=re.compile(r'^(?:에서는|에서만|에선|에는|에만|에서|만|의|은|는|을|를|에)(?:\s*대해)?\s*')
_CHANGE=re.compile(r'바꿔|바꾸|변경|수정|적용|제한|줄여|늘려|설정|계산|맞춰|맞추|낮춰|높여|내려|올려|잡아|해제|삭제|제외|없애|빼|지워|남겨|복사|복제|해\s*줘|봐\s*줘')
_VERB=r'(?:바꿔|바꾸고|변경(?:해|하고)?|수정(?:해|하고)?|적용(?:해|하고)?|제한(?:해|하고)?|설정(?:해|하고)?|계산(?:해|하고)?|맞춰|맞추고|잡아|잡고|줄여|늘려|내려|올려|낮춰|낮추고|높여|높이고|해|하고)'
_ENDING=r'\s*(?:주(?:세요|실래요|시겠어요|실\s*수\s*있나요)?|줘요?|주세요|볼래|요|볼까요)?\s*[.?!]*$'
_BUDGET_VALUE=re.compile(rf'^{_BUDGET_NAME}{_CASE_VALUE}\s*(?:이하|이내|까지)?\s*(?:으로|로)?\s*{_VERB}{_ENDING}')
_BUDGET_DELTA=re.compile(rf'^{_BUDGET_NAME}{_CASE_VALUE}\s*(?:만큼|만|을)?\s*(?P<direction>줄여|내려|늘려|올려){_ENDING}')
_LIMIT_NAME=r'(?P<industry>산업\s*(?:시설|사업장|부문)?|공장)|(?P<all>(?:전체\s*)?사업장(?:\s*(?:수|개수))?)'
_SITE_LIMIT=re.compile(rf'^(?:{_LIMIT_NAME})(?:\s*(?:상한|제한))?(?:만|은|는|을|를)?\s*(?:최대|상한)?\s*'
                       rf'(?P<count>{_COUNT})\s*(?:곳|개소|사업장)\s*(?:이하|이내|까지|만)?\s*(?:으로|로)?\s*{_VERB}{_ENDING}')
_REMOVE=re.compile(rf'^(?:{_LIMIT_NAME})(?:의)?\s*(?:수\s*)?(?:상한|제한)(?:은|는|을|를)?\s*(?:해제(?:해)?|삭제(?:해)?|없애|빼){_ENDING}')
_TARGET_LABEL=re.compile(rf'\s*(?:의\s*)?(?:{_TARGET_NAME}|최소|(?:최소\s*)?감축량\s*하한)(?:만|도)?\s*')
_TARGET_TAIL=re.compile(rf'\s*(?:이상|하한|최소)?\s*(?:만|으로|로)?\s*(?:다시\s*)?(?:{_VERB}|하고|적용하고){_ENDING}')
_TARGET_MISSING=re.compile(rf'\s*(?:은|는|을|를|도|만)?\s*(?:좀\s*)?(?:낮춰|높여|바꿔|조정(?:해)?|바꾸고\s*싶(?:어요|습니다)){_ENDING}')
_VALUE_REPLY=re.compile(rf'{_EFFECT.pattern}\s*(?:(?:으로|로|입니다|이에요|이요|예요|이상)\s*)?요?\s*[.!?]*$',re.I)
_PURPOSE_REPLY_TAIL=re.compile(r'\s*(?:(?:안|기준)\s*)?(?:으로|로|입니다|이에요|이요|예요)?요?\s*[.!?]*$')
_RELEASE_TAIL=re.compile(rf'(?:해)?{_ENDING}')
_GOAL_LEAD=re.compile(r'^(?:(?:비교|최적화|선택)\s*기준|목적)(?:은|는|을|를)?\s*')
_GOAL_TAIL=re.compile(rf'\s*(?:안|기준)?\s*(?:으로|로)?\s*(?:다시\s*)?(?:{_VERB}|봐|비교(?:해)?|보여)?{_ENDING}')
_REPLACE_GOAL=re.compile(r'(?:가\s*아니라|이\s*아니라|\s+대신|\s+말고)\s*')
_ALTER_FIELDS='비교안별 예산, 전체 사업장·산업시설 상한, 물질별 최소 감축 목표 또는 비교 기준'
_NOT_EDIT=re.compile(r'하지\s*말|지\s*말|말고|대신|아니라|않|그대로')
_CONTINUED=re.compile(r'^(?:그리고|다만|대신)\s+')
_CANCEL=re.compile(r'(?:(?:방금|이번)\s*)?(?:변경(?:을|은)?\s*)?취소(?:해\s*줘|할게요|할래요)?[.!]?')
_COPY=re.compile(r'^\s*(?:(?:하나|한\s*번)\s*)?(?:복사|복제)\s*(?:해서|해\s*두고|하고|해)?\s*')
_CREATE_TAIL=re.compile(rf'(?:새\s*(?:비교\s*)?안|(?P<ordinal>{_ORDINAL})\s*(?:비교\s*)?안)(?:을|도|으로|로)?\s*'
                        rf'(?:추가(?:해)?|비교(?:해)?|만들어){_ENDING}')
_COPY_SUFFIX=re.compile(r'\s*(?:추가(?:해)?|만들어)\s*(?:줘|주세요)[.!?]*$')
_COPY_BUDGET=re.compile(rf'^{_BUDGET_NAME}{_CASE_VALUE}\s*(?P<same>그대로(?:\s*두고)?)?\s*(?:으로|로)?[.!?]*$')
_COPY_COUNT=re.compile(rf'^(?:{_LIMIT_NAME})\s*(?:상한|제한)\s*(?:만|은|는|을|를)?\s*(?P<count>{_COUNT})\s*(?:곳|개소)\s*(?:만|인|으로|로)?[.!?]*$')
_CHAIN=re.compile(r'(?:맞추고|바꾸고|설정하고|적용하고|제한하고|낮추고|높이고|잡고|그대로\s*두고|(?<=\d[원곳])\s*하고|(?:으로|로)\s*하고)\s*[,;]?\s*')
_EXCLUDE=re.compile(rf'^(?:하나\s*(?:를|만)?\s*)?(?:(?:현재\s*)?비교\s*에서\s*)?'
                    rf'(?:빼(?:고)?|지워|(?:제외|삭제)(?:해|하고)?|없애){_ENDING}')
_CASE_DESIGNATOR=rf'{_ORDINAL}\s*(?:비교\s*)?(?:안)?'
_KEEP_CASES=re.compile(rf'(?<![가-힣\d])(?P<keep>{_CASE_DESIGNATOR}(?:\s*(?:,|와|과|및|그리고)\s*{_CASE_DESIGNATOR})*)'
                       rf'\s*(?:(?P<only>만)\s*(?:다시\s*)?(?:비교(?:해)?|계산(?:해)?|남겨)|(?:은|는|을|를)?\s*남겨){_ENDING}')
_DESIGNATOR=re.compile(rf'(?P<ordinal>{_ORDINAL})\s*(?:비교\s*)?(?:안)?')


def _positions(match,budgets):
    if ordinal:=match['ordinal'] if 'ordinal' in match.re.groupindex else None:
        number=re.match(r'\d+',ordinal)
        position=int(number[0]) if number else _ORDINALS[re.sub(r'\s*번\s*째$','',ordinal)]
        valid=1<=position<=len(budgets)
        if valid and 'value' in match.re.groupindex and match['value']:
            valid=budgets[position-1]==_money(match)
        return [position] if valid else []
    if 'value' in match.re.groupindex and match['value']:
        amount=_money(match)
        return [index for index,value in enumerate(budgets,1) if value==amount]
    return []


def _clauses(text):
    chunks=[]
    start=0
    retained_tail=_KEEP_CASES.search(text)
    stops=[(end,next_start) for end,next_start in confirmation_boundaries(text)
           if not retained_tail or not retained_tail.start()<=end<retained_tail.end()]
    for end,next_start in [*stops,(len(text),len(text))]:
        if chunk:=text[start:end].strip():
            retained=_KEEP_CASES.search(chunk)
            if retained:
                chunk=chunk[:retained.start()].rstrip(' ,;')
            cursor=0
            for ref in _REFERENCE.finditer(chunk):
                if ref.start() and _REFERENCE.search(chunk,cursor,ref.start()):
                    if _CREATE_TAIL.match(chunk,ref.start()) and re.search(r'복사|복제',chunk[cursor:ref.start()]):
                        continue
                    chunks.append(chunk[cursor:ref.start()].strip())
                    cursor=ref.start()
            if chunk[cursor:].strip():
                chunks.append(chunk[cursor:].strip())
            if retained:
                chunks.append(retained[0])
        start=next_start
    return chunks


def _entry(part):
    if _KEEP.fullmatch(part):
        return ()
    if _EXCLUDE.fullmatch(part):
        return 'remove',True
    purpose=_GOAL_LEAD.sub('',part,count=1)
    replaced=_REPLACE_GOAL.split(purpose,maxsplit=1)
    if len(replaced)==2 and (_decision(replaced[0]) or re.fullmatch(r'\w+(?:\.\d+)?\s*최대',replaced[0].strip())):
        purpose=replaced[-1]
    if not _NOT_EDIT.search(purpose) and (choice:=_decision(purpose)) and choice[2]==0 and _GOAL_TAIL.fullmatch(purpose[choice[3]:]):
        return choice[0],choice[1]
    if _NOT_EDIT.search(part) or not _CHANGE.search(part):
        return None
    if raw:=_BUDGET_DELTA.fullmatch(part):
        delta=_money(raw)*(-1 if raw['direction'] in ('줄여','내려') else 1)
        return 'budget_delta',delta
    if raw:=_BUDGET_VALUE.fullmatch(part):
        return 'budget',_money(raw)
    if raw:=_SITE_LIMIT.fullmatch(part):
        return ('industry_cap' if raw['industry'] else 'site_cap'),_count(raw['count'])
    if raw:=_REMOVE.match(part):
        return ('industry_cap' if raw['industry'] else 'site_cap'),None
    if species:=_SPEC.match(part):
        key='target:'+species.lastgroup.replace('_','.')
        if (raw:=_RELEASE_TARGET.match(part,species.end())) and _RELEASE_TAIL.fullmatch(part[raw.end():]):
            return key,None
        if label:=_TARGET_LABEL.match(part,species.end()):
            if (amount:=_EFFECT.match(part,label.end())) and not amount['unknown'] and _TARGET_TAIL.fullmatch(part[amount.end():]):
                return key,_kg(amount)
            if _TARGET_MISSING.fullmatch(part[label.end():]):
                return 'value:'+key,None
    return None


def _entries(part,*,copy=False):
    start=0
    clauses=[]
    for link in _CHAIN.finditer(part):
        remaining=part[link.end():].strip()
        if remaining and not remaining.startswith('싶'):
            clauses.append(part[start:link.end()].strip().rstrip(',;'))
            start=link.end()
    clauses.append(part[start:].strip())
    entries=[]
    for clause in clauses:
        entry=_entry(clause)
        if entry==() or copy and not clause:
            continue
        if entry is None and copy:
            if budget:=_COPY_BUDGET.fullmatch(clause):
                entry=('same_budget' if budget['same'] else 'budget',_money(budget))
            elif count:=_COPY_COUNT.fullmatch(clause):
                entry=('industry_cap' if count['industry'] else 'site_cap',_count(count['count']))
        if entry is None:
            return None
        entries.append([*entry,clause])
    return entries


def _item(position,slot,value,quote,budgets):
    base=budgets[position-1]
    row={}
    if slot=='budget_delta':
        row['operation']=dict(kind='offset',base=base,operand=value,unit='원')
        slot,value='budget',base+value
    if slot=='budget' and not 0<=value<=1e12:
        raise ValueError(f'{position}번 안의 변경 후 예산을 원 단위로 알려주세요.')
    label=(CASE_LIMITS[slot]+' 상한(곳)' if slot in CASE_LIMITS else
           {'budget':'예산(원)','decision':'비교 기준','copy':'비교안 복사','remove':'현재 비교에서 제외'}.get(slot,slot[7:]+' 최소 감축(kg)'))
    return dict(key=f'{CASE_PREFIX}{position}:{slot}',value=value,quote=quote,label=f'{position}번 안 ({n(base)}원) '+label,**row)


def _requested_value(check,text):
    if choices:=check['choices']:
        if (index:=choice_position(text)) and index<=len(choices):
            return choices[index-1]
        if raw:=_decision(text):
            if raw[0]=='decision' and raw[1] in choices and raw[2]==0 and _PURPOSE_REPLY_TAIL.fullmatch(text[raw[3]:]):
                return raw[1]
        return next((value for value in choices if text.strip().rstrip('.!?')==decision_label(value)),None)
    return _kg(raw) if (raw:=_VALUE_REPLY.fullmatch(text)) and not raw['unknown'] else None


def prepare(previous,text,known):
    """Return validated candidates or a draft tied to the existing calculation."""
    fields=previous['fields']
    budgets=fields.get('budget_cases')
    seal=(previous.get('result') or {}).get('seal')
    if not budgets or not seal:
        return None
    pending=previous.get('joint_case_draft') or {}
    if pending.get('seal')!=seal:
        pending={}
    if pending and _CANCEL.fullmatch(text):
        return dict(cancel=True,previous_clarification=pending['previous_clarification'])
    clauses=_clauses(text)
    awaiting=list(pending.get('awaiting',()))
    unresolved=list(pending.get('unbound',()))
    answers=[(clause,_requested_value(awaiting[0],clause)) for clause in clauses] if awaiting else []
    matches=[(clause,_ANSWER_ORDINAL.fullmatch(clause) or _ANSWER_VALUE.fullmatch(clause)) for clause in clauses] if unresolved and not awaiting else []
    references={clause:match for clause in clauses
                if (match:=_REFERENCE.match(clause,lead.end() if (lead:=_CONTINUED.match(clause)) else 0))}
    keep=[(clause,match) for clause in clauses if (match:=_KEEP_CASES.fullmatch(clause))]
    replying=any(value is not None for _,value in answers) or any(match for _,match in matches)
    if not references and not keep and not replying and not (awaiting and any(_COMMON.match(clause) for clause in clauses)):
        if awaiting and (_decision(text) or _EFFECT.match(text)):
            return dict(prompt=pending['prompt'],choices=pending['choices'],draft=pending)
        return None
    if not pending and not keep and not _CHANGE.search(text):
        return None
    items=dict(pending.get('items',{}))
    source=pending['source']+'\n확인 답변: '+text if pending else text
    original=pending.get('previous_clarification',previous.get('clarification'))
    if previous.get('joint_input_draft') or previous.get('joint_decision_input'):
        return dict(prompt='앞서 확인 중인 조건을 먼저 확정하거나 취소한 뒤 비교안을 수정해 주세요.',choices=[])

    def hold(prompt,choices=()):
        draft=dict(seal=seal,items=items,unbound=unresolved,source=source,previous_clarification=original,
                   awaiting=awaiting,prompt=prompt,choices=list(choices))
        return dict(prompt=prompt,choices=list(choices),draft=draft)

    def put(item):
        key=item['key']
        if key in items and items[key]['value']!=item['value']:
            raise ValueError(item['label']+'의 최종값 하나를 알려주세요.')
        items[key]=item

    def bind(position,entries,*,proof=None,copy_quote=None):
        base=budgets
        if copy_quote:
            if any(slot=='same_budget' and value!=budgets[position-1] for slot,value,_ in entries):
                raise ValueError('복사할 안의 기존 예산과 새 안에 적은 금액이 달라요. 적용할 예산을 알려주세요.')
            base=[*budgets,budgets[position-1]]
            origin=position
            position=len(base)
            put({**_item(position,'copy',origin,copy_quote,base),**(proof or {})})
        for slot,value,quote in entries:
            if slot=='same_budget':
                continue
            if slot=='decision_options' or slot.startswith('value:'):
                awaiting.append(dict(position=position,slot='decision' if slot=='decision_options' else slot[6:],
                                     choices=value if slot=='decision_options' else [],quote=quote))
            else:
                if awaiting and awaiting[0]['slot']==slot and awaiting[0]['position'] in (None,position):
                    awaiting.pop(0)
                put({**_item(position,slot,value,quote,base),**(proof or {})})

    try:
        supplied=[(clause,value) for clause,value in answers if value is not None]
        skip=set()
        if supplied:
            if len({value for _,value in supplied})!=1:
                return hold(pending['prompt'],pending['choices'])
            clause,value=supplied[0]
            check=awaiting.pop(0)
            slot,position,quote=check['slot'],check['position'],check['quote']
            proof=dict(value_quote=clause)
            if position:
                copied=items.get(f'{CASE_PREFIX}{position}:copy')
                base=[*budgets,budgets[copied['value']-1]] if copied else budgets
                put({**_item(position,slot,value,quote,base),**proof})
            else:
                if 'positions' in check:
                    proof['positions']=check['positions']
                unresolved.append([slot,value,quote,proof])
            skip.update(phrase for phrase,_ in supplied)
        for clause,match in matches:
            if unresolved and match:
                chosen=_positions(match,budgets)
                slot,value,quote,*meta=unresolved[0]
                details=meta[0] if meta else {}
                if len(chosen)==1 and chosen[0] in details.get('positions',range(1,len(budgets)+1)):
                    proof={**{k:v for k,v in details.items() if k!='positions'},'scope_quote':clause}
                    if slot in ('copy','edits'):
                        bind(chosen[0],value,proof=proof,copy_quote=quote if slot=='copy' else None)
                    else:
                        bind(chosen[0],[(slot,value,quote)],proof=proof)
                    unresolved.pop(0)
            if match:
                skip.add(clause)
        for clause in clauses:
            if clause in skip or any(clause==quote for quote,_ in keep):
                continue
            if match:=references.get(clause):
                part=_LEAD.sub('',clause[match.end():].lstrip(),count=1)
                copies=_COPY.match(part)
                if copies:
                    if len(budgets)>=3 or any(key.endswith(':copy') for key in items):
                        raise ValueError('비교안은 최대 세 개까지 열 수 있어요. 현재 안을 기준으로 조건을 수정할 수 있습니다.')
                    part=part[copies.end():].strip()
                    tail=_CREATE_TAIL.search(part)
                    if tail and tail.end()==len(part):
                        if tail['ordinal'] and _positions(tail,[*budgets,0])!=[len(budgets)+1]:
                            raise ValueError(f'복사한 안은 {len(budgets)+1}번 안으로 추가됩니다. 그 안에 적용할 조건을 알려주세요.')
                        part=part[:tail.start()].strip()
                    else:
                        part=_COPY_SUFFIX.sub('',part).strip()
                    if part in ('줘','주세요','만'):
                        part=''
                entries=_entries(part,copy=bool(copies))
                if entries is None or (not copies and _REFERENCE.search(clause,match.end())):
                    raise ValueError('비교안별로 바꿀 조건을 알려주세요. '+_ALTER_FIELDS+'을 한 항목씩 적어 주세요.')
                if len(entries)==1 and not copies:
                    entries[0][2]=clause
                positions=_positions(match,budgets)
                if len(positions)==1:
                    proof=dict(scope_quote=match[0]) if len(entries)>1 or copies else None
                    bind(positions[0],entries,proof=proof,copy_quote=clause if copies else None)
                elif entries or copies:
                    unknown=positions or list(range(1,len(budgets)+1))
                    if len(entries)==1 and entries[0][0].startswith('value:') and not copies:
                        slot,value,origin=entries[0]
                        awaiting.append(dict(position=None,slot=slot[6:],choices=[],quote=origin,positions=unknown))
                    elif len(entries)==1 and entries[0][0]=='decision_options' and not copies:
                        awaiting.append(dict(position=None,slot='decision',choices=entries[0][1],quote=clause,positions=unknown))
                    else:
                        unresolved.append(['copy' if copies else 'edits',entries,clause,dict(positions=unknown)])
            elif _COMMON.match(clause):
                checks={}
                common=extract(clause,known,continuing=True,base=fields,reviews=checks)
                if checks or not common or {'budget','budget_cases','scope','years','decision_options'} & common.keys():
                    raise ValueError('공통으로 바꿀 후보 조건이나 감축 기준을 항목과 단위로 알려주세요.')
                for item in common.values():
                    put(item)
            elif _CHANGE.search(clause) or re.search(r'\d',clause):
                raise ValueError('이 조건도 어느 비교안에 적용할지 알려주세요. 모두에 적용하려면 “공통”이라고 적어 주세요.')
        if keep:
            named=[{position for item in _DESIGNATOR.finditer(match['keep'])
                    for position in (_positions(item,budgets) or [0])} for _,match in keep]
            if 0 in named[0] or any(positions!=named[0] for positions in named[1:]):
                raise ValueError('현재 비교에서 남길 안의 번호를 한 번 더 알려주세요.')
            removed=set(range(1,len(budgets)+1))-named[0]
            explicit={int(key.split(':')[1]) for key in items if key.endswith(':remove')}
            waiting=[entry for entry in unresolved if entry[0]=='edits' and all(slot=='remove' for slot,_,_ in entry[1])]
            if not explicit<=removed or any(not (removed & set(entry[3]['positions'])) for entry in waiting):
                items={key:row for key,row in items.items() if not key.endswith(':remove')}
                unresolved=[entry for entry in unresolved if entry not in waiting]
                raise ValueError('제외할 안과 남길 안의 번호가 서로 겹쳐요. 남길 안의 번호만 알려주세요.')
            if only:=next((clause for clause,match in keep if match['only']),None):
                unresolved=[entry for entry in unresolved if entry not in waiting]
                for position in sorted(removed-explicit):
                    bind(position,[('remove',True,only)])
            elif waiting:
                unresolved=[[*entry[:3],{**entry[3],'positions':sorted(removed & set(entry[3]['positions']))}]
                            if entry in waiting else entry for entry in unresolved]
            elif not explicit:
                raise ValueError('현재 비교에서 제외할 안의 번호를 알려주세요. 지정한 안만 남기려면 “1번 안만 남겨줘”처럼 적어 주세요.')
        if awaiting:
            check=awaiting[0]
            subject=f'{check["position"]}번 안의 ' if check['position'] else ''
            if check['choices']:
                choices=[decision_label(value) for value in check['choices']]
                return hold(subject+'비교 기준을 골라 주세요. '+', '.join(choices),choices)
            return hold(subject+check['slot'][7:]+' 최소 감축량을 kg 또는 톤으로 알려주세요.')
        if unresolved:
            entry=unresolved[0]
            allowed=entry[3].get('positions',range(1,len(budgets)+1)) if len(entry)>3 else range(1,len(budgets)+1)
            options=[f'{index}번 안 · {n(budgets[index-1])}원' for index in allowed]
            return hold('어느 비교안에 적용할까요? '+', '.join(options)+' 중 하나를 알려주세요.',options)
        return dict(items=items,source=source) if items else hold('바꿀 조건을 비교안과 함께 알려주세요.')
    except ValueError as error:
        return hold(str(error))
