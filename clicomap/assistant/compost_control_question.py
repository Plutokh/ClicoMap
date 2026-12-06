"""Preserve compost study boundaries and apply grounded changes atomically."""

from copy import deepcopy

from clicomap.planning.compost_control import COST, DUCT, EVIDENCE, FARM, INPUTS, assess, validate_fields
from clicomap.reporting.compost_control import KIND, LABELS, TITLES, build

from .active_reply import (calculation_inputs, clarification_choices, defer_questions, finish_and_advance,
                           followup_fields, followup_purpose, has_review_plan, hold_input, merge_relative, preserve_questions, record_edits,
                           proposed_purpose, split_followup, verify_fields)
from .compost_control_intake import PURPOSE_TARGETS, REPLAY, RESET, extract, names_project, opening
from .conversation_state import archive_result, result_revision
from .provider import ProviderError
from .region_intake import is_region_reply, resolve


GROUPS = {
    'performance': ('mass','moisture',*DUCT,*COST),
    'wastewater': (*COST,'mass','moisture'),
    'evidence': EVIDENCE,
    'incidence': (*COST,*FARM),
}
GUIDANCE = {
    'performance':'완성 퇴비의 건조 중량으로 나눕니다. 세정탑 입·출구에서 각각 농도와 풍량을 곱해 같은 시간당 질량으로 맞춥니다.',
    'wastewater':'같은 장비의 설치비와 증가한 폐수 처리비를 같은 월 단위로 비교합니다.',
    'evidence':'수분이 다른 두 시기에는 농도만으로 세정 성능을 비교하기 어렵습니다. 각 시기의 풍량, 시료의 위치·방법과 부숙 조건을 함께 확인할 수 있습니다.',
    'incidence':'처리장 운영비에는 폐수와 기타 운영비를 합산합니다. 농가가 피한 비용은 농가 쪽 월 지표로 따로 표시합니다.',
}
ASK = {
    'mass':'해당 달 완성 퇴비 생산량을 톤/월로 알려주세요. 예를 들어 ‘완성 퇴비 생산량 300톤/월, 습중량 기준’처럼 입력할 수 있습니다.',
    'material':'월 퇴비량은 원료 반입량인가요, 완성 퇴비 생산량인가요? 습중량과 건조중량 중 어느 기준인지도 알려주시면 함께 반영합니다.',
    'basis':'완성 퇴비량은 습중량인가요, 건조중량인가요?',
    'duct_pair':'세정탑 입구와 출구를 같은 시각과 같은 기체 기준으로 측정했나요? 같다면 ‘세정탑 유입·유출 동시 측정, 같은 기체 기준’이라고 알려주세요.',
    'representative':'이 측정 조건이 월 가동을 대표하나요? 대표한다면 ‘같은 시료 조건이 월 가동을 대표’라고 확인해 주세요.',
    'capital_month':'월로 환산한 설치비나 총 설치비·설비 수명·실질 할인율을 알려주세요.',
    'other':'폐수를 제외한 기타 월 운영비나 폐수를 포함한 처리장 월 총운영비를 알려주세요.',
    'new_rate':'변경 폐수 처리단가(원/m³)나 변경 월 폐수량(m³/월) 중 바뀌는 항목을 알려주세요.',
    'avoided':'농가 월 회피비용이나, 같은 비용 범위의 농가 기준·변경 월 처리비를 알려주세요.',
}


def relevant(fields):
    return GROUPS.get(fields.get('mode'),())


def _first(keys, fields):
    return next((key for key in keys if key not in fields),None)


def _cost_key(fields, work, *, installation, compare=False):
    if installation and 'capital' not in work:
        return (_first(('life','discount'),fields) if 'capex' in fields else 'capital_month')
    if 'operating_month' not in fields:
        missing = _first(('water','rate','other'),fields)
        if missing:
            return missing
    if compare:
        return _first(('water','rate'),fields) or ('new_rate' if 'new_wastewater' not in work else None)
    return None


def _prompt(fields, work):
    mode = fields['mode']
    if mode == 'evidence':
        return _first(('a_w','b_w','a_c','a_q','b_c','b_q'),fields)
    if mode == 'wastewater':
        return _cost_key(fields,work['cost'],installation=True,compare=True)
    if mode == 'incidence':
        missing = _cost_key(fields,work['cost'],installation=False)
        if missing:
            return missing
        if 'farm_avoided' not in work['cost']:
            return _first(('farm_before','farm_after'),fields) if {'farm_before','farm_after'} & fields.keys() else 'avoided'
        return None
    if 'mass' not in fields or fields.get('material')=='raw':
        return 'mass'
    missing = _first(('material','basis'),fields)
    if missing:
        return missing
    if fields.get('basis')=='wet' and 'moisture' not in fields:
        return 'moisture'
    if missing:=_first(('in_c','out_c','in_q','out_q'),fields):
        return missing
    if not fields.get('duct_pair'):
        return 'duct_pair'
    if not fields.get('representative'):
        return 'representative'
    if 'hours' not in fields:
        return 'hours'
    return _cost_key(fields,work['cost'],installation=True)


def try_respond(previous, text, regions, *, config=None, context_question=None, deferred_inputs=None):
    from .conversation import new_state

    if RESET.search(text):
        return None
    previous = previous or new_state()
    active = bool(previous.get('route')==KIND and previous.get('fields',{}).get('mode'))
    start = opening(text,active)
    goals,parts = (split_followup(text,PURPOSE_TARGETS,new_project=not active,review_plan=active and has_review_plan(previous),
                                  review_choices=previous.get('purpose_options',{}).values())
                   if active or names_project(text) else ((),[]))
    if not (active or start or goals):
        return None
    old = previous['fields'] if active else {}
    pending = (previous.get('clarification') or {}).get('field') if active else None
    region,issue = resolve(text,regions)
    region_reply = region and is_region_reply(text,region,regions)
    moved = region and old.get('region') not in (None,region)
    if active and not (issue or moved):
        if advanced := finish_and_advance(previous,text,regions,try_respond,config=config,targets=PURPOSE_TARGETS,
                                           titles=TITLES,relevant=relevant):
            return advanced
    confirmed = held = None
    sequence = ()
    if (active or goals) and not (issue or moved):
        if active and goals:
            start = opening(goals[0],active)
        start,confirmed,held,sequence = followup_purpose(previous,text,start,PURPOSE_TARGETS,TITLES,GUIDANCE,config,
                                                         goals=goals,active=active)
    questions = []
    try:
        extraction_fields = {**old,'mode':start[0]} if old and start else old
        parsed,edits,questions = followup_fields(
            previous,text,goals,parts,regions,extraction_fields,extract,pending,
            new_scope=not active or moved,deferred_inputs=deferred_inputs,
        ) if text!=REPLAY else ({},{},[])
        reset = not active or moved or any(key in old and key in parsed and old[key]!=parsed[key]['value'] for key in ('basis','material'))
        merge_relative(parsed,edits,questions,previous,reset=reset)
    except ValueError as error:
        parsed,problem = {},str(error)
    else:
        problem = None
    if held:
        parsed.pop('mode',None)
        if active and not parsed and not problem and not questions:
            return held
    elif start:
        parsed['mode'] = proposed_purpose(start,confirmed,sequence,text)
    if not (start or parsed or problem or questions or region_reply or text==REPLAY):
        return hold_input(previous,text,regions) if active else None
    snapshot = deepcopy(previous or new_state())
    names = {row['code']:row['name'] for row in regions}
    fields = dict(old) if not moved else {'mode':old['mode']}
    if start:
        fields.setdefault('mode',start[0])
    question = context_question or ((snapshot['question']+'\n' if old and not moved else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=fields.copy(),revision=snapshot['revision']+1,
                 history=snapshot['history'],question=question,
                 messages=[*snapshot['messages'][-38:],dict(role='user',content=text)])

    def reply(body, field=None, ask=None, preserve=False):
        if preserve:
            state['fields'] = deepcopy(old)
            preserve_questions(state,snapshot)
        if preserve and snapshot.get('result'):
            state.update(result=snapshot['result'],result_revision=result_revision(snapshot),question=snapshot['question'])
        if ask:
            state['clarification'] = dict(prompt=ask,choices=clarification_choices(state),
                                          reason='같은 월과 물리·비용 범위의 자료를 사용합니다.')
            if field:
                state['clarification']['field'] = field
            if state.get('purpose_kind')!='next':
                state['view_request'] = '대화'
        state['messages'].append(dict(role='assistant',content=body))
        return state

    if problem or issue:
        ask = problem or str(issue)
        return reply(ask,pending,ask,preserve=active)
    if region:
        name = names[region]
        fields.update(region=region,region_name=name)
        if quote:=next((part for part in reversed(name.split()) if part in text),None):
            parsed['region_name'] = dict(key='region_name',label=LABELS['region_name'],value=name,quote=quote)
    updates = {key:item['value'] for key,item in parsed.items()}
    scope_change = any(key in updates and fields.get(key) not in (None,updates[key]) for key in ('basis','material'))
    if scope_change and {'mass','moisture'} & edits.keys():
        ask = '퇴비의 중량 기준이나 공정 범위를 바꿀 때는 새 범위의 생산량과 수분율을 알려주세요.'
        return reply(ask,ask=ask,preserve=active)
    if scope_change:
        # Existing mass and moisture were attached to the previously confirmed stage and basis.
        for key in ('mass','moisture'):
            if key not in updates:
                fields.pop(key,None)
    for group,competitors in ((('capex',),('capital_month',)),(('capital_month',),('capex','life','discount')),
                             (('operating_month',),('other',)),(('other',),('operating_month',)),
                             (('avoided',),('farm_before','farm_after')),(('farm_before','farm_after'),('avoided',))):
        if updates.keys() & set(group):
            for key in competitors:
                if key not in updates:
                    fields.pop(key,None)
    fields.update(updates)
    model_fields = calculation_inputs(fields,questions)
    for key,item in parsed.items():
        item['label'] = LABELS.get(key,item['label'])
    try:
        validate_fields(model_fields)
        if any(item['quote'] not in text for item in parsed.values()):
            raise ValueError('이번 문장에서 항목과 단위를 함께 확인해 주세요.')
        verified = verify_fields(text,parsed,
                                 '원료 반입과 완성품, 습중량과 건조중량을 구분하세요. 세정탑 입출구와 시간 전후, 처리장과 농가 비용의 원문 범위를 유지하세요.',
                                 config,confirmed)
        work = assess(model_fields)
    except (ValueError,ProviderError) as error:
        if isinstance(error,ProviderError):
            state.update(interpreter='llm_rejected',
                         extraction=dict(message=text,interpreter='llm_rejected',failure_code=error.code,read_only=True,applied_fields={}))
            ask = 'AI가 이번 입력을 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.'
        else:
            ask = str(error)
        return reply(ask,pending,ask,preserve=active)
    archive_result(snapshot)
    state.update(fields=fields,history=snapshot['history'])
    if verified:
        values = {item['key']:item['value'] for item in verified}
        state.update(interpreter='compatible_llm',extraction=dict(message=text,interpreter='compatible_llm',
                     ai_updates=values,applied_fields=values,
                     proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                     status='accepted',reason='원문과 단위 확인') for item in verified]))
    record_edits(state,parsed,edits,snapshot,questions)
    key = _prompt(model_fields,work)
    ask = ASK.get(key)
    if key and ask is None:
        label,unit = INPUTS[key]
        ask = f'{label} 값을 {unit} 단위로 알려주세요.'
    key,ask = defer_questions(state,previous,questions,held,key,ask,selected=start[0] if start else None,
                              reset=not active or moved,sequence=sequence)
    if state.get('purpose_unselected') or held and not active:
        return reply(ask,key,ask)
    result = build(model_fields,question,None if state.get('purpose_kind')=='next' else ask)
    parts = [GUIDANCE[fields['mode']]] if start or not result['summary'] else []
    if active and not moved and old.get('mode') != fields['mode']:
        parts.insert(0,f'이번 검토는 **{TITLES[fields["mode"]]}**입니다. 같은 시설에서 확인한 조건을 이어 씁니다.')
    if scope_change and 'mass' not in updates:
        parts.append('퇴비량 기준을 바꾸어 해당 범위의 월 중량을 다시 확인합니다.')
    if result['summary']:
        parts.append(result['summary'])
        state['result'] = result
    if ask:
        parts.append(ask)
    return reply('\n\n'.join(parts),key,ask)
