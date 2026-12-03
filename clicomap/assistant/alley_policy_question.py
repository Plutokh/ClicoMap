"""Confirm only the inputs needed for the active alley comparison."""

from copy import deepcopy
import re

from clicomap.planning.alley_policy import INPUTS, calculate
from clicomap.reporting.alley_policy import KIND, TITLES, build

from .active_reply import (calculation_inputs, clarification_choices, defer_questions, finish_and_advance,
                           followup_fields, followup_purpose, has_review_plan, hold_input, merge_relative, preserve_questions, record_edits,
                           proposed_purpose, split_followup, verify_fields)
from .alley_policy_intake import BARE, PURPOSE_TARGETS, REPLAY, RESET, extract, names_project, numeric_reply, opening
from .conversation_state import archive_result, result_revision
from .provider import ProviderError
from .region_intake import is_region_reply, resolve


LABELS={'mode':'검토 항목','region_name':'검토 지역','scope':'예산 범위','footprint':'두 사업이 사용하는 골목',
        'priority':'우선 물질','marker':'VOC 표지물질','wind_pair':'골목·배경 동시간대','wind_inclusive':'저풍속 기준 경계 포함',
        'measure_pair':'전후 지점·시간대·측정방법 일치'}
GUIDANCE={
    'budget':'첫해 예산과 지원 골목 수를 적용해 인쇄만, 조리만, 두 사업 동시 시행을 비교합니다. 같은 골목에서 시행하는 두 사업은 지원 골목 한 곳으로 계산합니다.',
    'wind':'사용자가 정한 기준으로 주간·저녁 풍속을 구분합니다. 각 시간대의 골목 농도에서 동시간 배경농도를 빼면 고른 시간대의 관측 차를 볼 수 있습니다.',
    'evidence':'VOC 표지물질 측정은 그 물질의 농도 변화를, PM2.5 측정은 그 지점의 입자 질량농도 변화를 보여줍니다. 전후 측정 조건을 맞추고 두 단위를 유지합니다.',
    'indicators':'인쇄 VOC 직접감축, 조리 PM2.5 직접감축, 주변 관측 농도를 각각 보여드립니다. 같은 예산 범위의 사업비가 있으면 해당 물질 1kg당 비용을 계산합니다.',
}
GROUPS={
    'budget':('budget','scope','site_cap','footprint','print_cost','cook_cost','print_voc','cook_pm'),
    'wind':('wind_cut','day_wind','evening_wind','day_street','day_background','evening_street','evening_background','wind_pair'),
    'evidence':('marker','voc_before','voc_after','pm_before','pm_after','measure_pair'),
    'indicators':('print_voc','cook_pm'),
}
ASK={
    'scope':'첫해 금액을 지자체 부담, 전체 공공지원금, 총사업비 중 어느 기준으로 비교할까요?',
    'footprint':'설치·지원할 위치도 두 사업이 같은 골목인가요? ‘두 사업을 같은 골목에서 시행’ 또는 ‘두 사업을 서로 다른 골목에서 시행’이라고 확인해 주세요.',
    'wind_pair':'주간과 저녁 각각의 골목·배경 자료가 동시간대에 측정됐나요? 같다면 ‘각 시간대의 골목과 배경 측정이 동시간대’라고 알려주세요.',
    'measure_pair':'전후 같은 지점·시간대·측정방법으로 비교했나요? 조건이 같으면 ‘전후 같은 지점, 같은 시간대, 같은 측정방법’이라고 알려주세요.',
    'marker':'전후 ppb에서 공통으로 비교할 VOC 물질을 알려주세요. ‘표지물질은 톨루엔’처럼 입력할 수 있습니다.',
}


def relevant(fields):
    mode=fields.get('mode')
    keys=GROUPS.get(mode,())
    if mode=='indicators':
        keys+=('print_cost','cook_cost','voc_before','voc_after','pm_before','pm_after')
    return tuple(key for key in keys if key in INPUTS)


def _prompt(fields):
    for key in GROUPS[fields['mode']]:
        if key not in fields:
            if key in ASK:
                return key,ASK[key]
            label,unit=INPUTS[key]
            return key,f'{label} 값을 {unit} 단위로 알려주세요.'
    return None,None


def try_respond(previous, text, regions, *, config=None, context_question=None, deferred_inputs=None):
    from .conversation import new_state

    if RESET.search(text):
        return None
    previous=previous or new_state()
    active=previous.get('route')==KIND
    start=opening(text,active=active)
    goals,parts=(split_followup(text,PURPOSE_TARGETS,new_project=not active,review_plan=active and has_review_plan(previous),
                                  review_choices=previous.get('purpose_options',{}).values())
                 if active or names_project(text) else ((),[]))
    if not (active or start or goals):
        return None
    old=previous['fields'] if active else {}
    pending=(previous.get('clarification') or {}).get('field') if active else None
    region,issue=resolve(text,regions)
    region_reply=region and is_region_reply(text,region,regions)
    changed=bool(region and old.get('region') and region!=old['region'])
    if active and not (issue or changed):
        if advanced := finish_and_advance(previous,text,regions,try_respond,config=config,targets=PURPOSE_TARGETS,
                                           titles=TITLES,relevant=relevant):
            return advanced
    confirmed = held = None
    sequence = ()
    if (active or goals) and not (issue or changed):
        if active and goals:
            start=opening(goals[0],active=active)
        start,confirmed,held,sequence = followup_purpose(previous,text,start,PURPOSE_TARGETS,TITLES,GUIDANCE,config,
                                                         goals=goals,active=active)
    mode=old.get('mode') or (start[0] if start else 'budget')
    wrong_unit=pending in INPUTS and numeric_reply(text,pending) is None and BARE.fullmatch(text)
    questions=[]
    try:
        fields_for_extraction = {**old,'mode':start[0] if start else mode} if active else {}
        parsed,edits,questions = followup_fields(
            previous,text,goals,parts,regions,fields_for_extraction,extract,pending,
            new_scope=not active or changed,deferred_inputs=deferred_inputs,
        ) if text!=REPLAY else ({},{},[])
        if goals:
            parsed.pop('mode',None)
        reset = not active or changed or any(key in old and key in parsed and old[key]!=parsed[key]['value'] for key in ('scope','marker'))
        merge_relative(parsed,edits,questions,previous,reset=reset)
    except ValueError as exc:
        parsed,error={},str(exc)
    else:
        error=None
    if held:
        parsed.pop('mode',None)
        if active and not parsed and not error and not questions:
            return held
    elif start:
        parsed['mode'] = proposed_purpose(start,confirmed,sequence,text)
    if not (start or parsed or error or questions or text==REPLAY or region_reply or wrong_unit):
        return hold_input(previous,text,regions) if active else None
    snapshot=deepcopy(previous or new_state())
    state=new_state()
    state.update(route=KIND,fields=deepcopy(old) if old else {'mode':mode},revision=snapshot['revision']+1,history=snapshot['history'],
                 question=context_question or ((snapshot['question']+'\n' if old and not changed else '')+text)[-4000:],
                 messages=[*snapshot['messages'][-38:],dict(role='user',content=text)])

    def reply(content,field=None,question=None,preserve=False):
        if preserve:
            preserve_questions(state,snapshot)
        if preserve and snapshot.get('result'):
            state.update(result=snapshot['result'],result_revision=result_revision(snapshot),question=snapshot['question'])
        if question:
            state['clarification']=dict(prompt=question,choices=clarification_choices(state),
                                        reason='같은 사업 범위와 단위의 입력으로 비교합니다.')
            if field:
                state['clarification']['field']=field
            if state.get('purpose_kind')!='next':
                state['view_request']='대화'
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if error or issue or wrong_unit:
        question=previous['clarification']['prompt'] if wrong_unit else error or str(issue)
        return reply(question,pending,question,preserve=active)
    if region:
        name=next(row['name'] for row in regions if row['code']==region)
        if quote:=next((word for word in reversed(name.split()) if word in text),None):
            parsed['region_name']=dict(key='region_name',label='검토 지역',quote=quote,value=name)
    fields={} if changed else dict(old)
    fields.setdefault('mode',mode)
    observation_moved = (parsed.get('mode',{}).get('value',mode)=='wind'
                         and re.search(r'(?:옆|다른|인접한)\s*골목',text))
    if observation_moved:
        for key in GROUPS['wind'][1:]:
            fields.pop(key,None)
    scope_changed='scope' in parsed and fields.get('scope') not in (None,parsed['scope']['value'])
    marker_changed='marker' in parsed and fields.get('marker') not in (None,parsed['marker']['value'])
    if ((observation_moved and set(GROUPS['wind'][1:]) & edits.keys())
            or (scope_changed and {'budget','print_cost','cook_cost'} & edits.keys())
            or (marker_changed and {'voc_before','voc_after'} & edits.keys())):
        question='새 골목·비용 범위·표지물질에는 그 범위에서 확인한 값을 단위와 함께 알려주세요.'
        return reply(question,question=question,preserve=active)
    if scope_changed:
        for key in ('budget','print_cost','cook_cost'):
            fields.pop(key,None)
    if marker_changed:
        if 'measure_pair' in fields:
            fields['pm_pair']=fields['measure_pair']
        for key in ('voc_before','voc_after','measure_pair'):
            fields.pop(key,None)
    if 'measure_pair' in parsed:
        fields.pop('pm_pair',None)
    fields.update({key:item['value'] for key,item in parsed.items()})
    if region:
        fields.update(region=region,region_name=name)
    model_fields=calculation_inputs(fields,questions)
    for key,item in parsed.items():
        item['label']=LABELS.get(key,item['label'])
    try:
        calculate(model_fields)
        verified=verify_fields(text,parsed,
                               '인쇄 VOC와 조리 PM2.5의 성과를 분리합니다. 첫해 예산 범위·골목 수와 관측 단위를 원문대로 확인하세요.',
                               config,confirmed)
    except (ValueError,ProviderError) as exc:
        keys=[key for key in parsed if key in INPUTS]
        if isinstance(exc,ProviderError):
            state['interpreter']='llm_rejected'
            state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=exc.code,read_only=True,applied_fields={})
            question='AI가 이번 조건을 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.'
        else:
            question=str(exc)
        return reply(question,keys[0] if len(keys)==1 else pending,question,preserve=active)
    archive_result(snapshot)
    state.update(fields=fields,history=snapshot['history'])
    if verified:
        values={item['key']:item['value'] for item in verified}
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',
                                                reason='원문에서 비교 조건을 확인') for item in verified])
    record_edits(state,parsed,edits,snapshot,questions)
    field,question=_prompt(model_fields)
    field,question=defer_questions(state,previous,questions,held,field,question,selected=start[0] if start else None,
                                   reset=not active or changed,sequence=sequence)
    if state.get('purpose_unselected') or held and not active:
        return reply(question,field,question)
    result=build(model_fields,state['question'],None if state.get('purpose_kind')=='next' else question)
    parts=[GUIDANCE[fields['mode']]] if start or not result['metrics'] else []
    if active and not changed and old.get('mode') != fields['mode']:
        parts.insert(0,f'이번 검토는 **{TITLES[fields["mode"]]}**입니다. 앞선 조건은 계산 기록에 남아 있습니다.')
    if observation_moved:
        parts.append('골목이 바뀌어 주간·저녁의 풍속과 농도 관측을 새로 확인합니다.')
    if scope_changed:
        parts.append('예산 범위가 바뀌어 해당 범위의 첫해 예산과 비용을 다시 확인합니다.')
    if marker_changed:
        parts.append('VOC 표지물질이 바뀌어 전후 표지물질 자료를 다시 확인합니다.')
    if fields['mode']=='wind' and fields.get('wind_pair') is False:
        parts.append('골목과 배경의 측정 시간대가 달라 각각의 기록만 표시합니다.')
    if fields['mode']=='evidence' and fields.get('measure_pair') is False:
        parts.append('전후 측정 조건이 달라 각각의 관측값을 표시합니다.')
    if result['metrics']:
        parts.append(result['summary'])
        state['result']=result
    if question:
        parts.append(question)
    return reply('\n\n'.join(parts),field,question)
