"""Handle slurry-storage followups without overwriting the active farm ledger."""

from copy import deepcopy
import re

from clicomap.planning.manure_storage import INPUTS, SITE_INPUTS, assess, validate_fields
from clicomap.reporting.manure_storage import KIND, TITLES, build

from .active_reply import (calculation_inputs, clarification_choices, defer_questions, finish_and_advance,
                           followup_fields, followup_purpose, has_review_plan, hold_input, merge_relative, preserve_questions, record_edits,
                           proposed_purpose, split_followup, verify_fields)
from .conversation_state import archive_result, result_revision, retain_turn
from .manure_storage_intake import PURPOSE_TARGETS, REPLAY, RESET, extract, names_project, opening
from .provider import ProviderError
from .region_intake import is_region_reply, resolve


GROUPS = {
    'rank': ('farms','covered'),
    'cover': ('farms',),
    'interval': ('days_a','days_b','tan','loss_rate','current','new','capacity','inflow'),
    'evidence': ('farms','animals'),
    'stages': ('animals','animal_tan','barn_tan','barn_loss','tan','days_a','loss_rate','current','capacity','inflow','haul_loss'),
}
GUIDANCE = {
    'rank': '같은 비용이면 현재 상태에서 새 덮개를 달았을 때 NH₃가 가장 많이 줄어드는 농가부터 비교합니다. 임시 덮개가 있는 농가는 기존 덮개를 기준으로 잡습니다.',
    'cover': '액상분뇨 저장조의 기존 덮개와 신규 덮개에서 나오는 NH₃ 차이를 농가별로 계산합니다. 전체 감축량에는 대상 농가별 자료가 필요합니다.',
    'interval': '같은 연간 질소 유입을 기준으로 반출 간격만 바꿉니다. 각 간격에서 현재 덮개와 신규 덮개의 차를 따로 계산합니다.',
    'evidence': '두수에 더해 평균 사육기간, 저장조 유입 총암모니아질소(TAN), 반출·잔량 일지와 해당 저장조의 암모니아 손실 자료가 필요합니다. 홍성군 공개 사업자료로는 질문에 나온 농가의 개별 계수를 확인할 수 없습니다.',
    'stages': '축사 배출 뒤 저장조에 들어간 TAN, 저장 뒤 외부 운반으로 넘어간 TAN을 차례로 대조합니다. 각 단계의 배출량과 인계 차이를 함께 볼 수 있습니다.',
}
HYDRAULIC_ASK = '하루 분뇨 유입량이 비슷하고 반출 때 저장조를 비우는 조건인가요? 맞다면 ‘균등 유입, 매 주기 전량 반출’이라고 알려주세요.'
PARTIAL_ASK = '반출 후 잔량이 있는 저장조는 이 비교식을 그대로 적용할 수 없습니다. 실측 자료나 잔량 없는 가상 비교를 원하시면 해당 조건을 알려주세요.'
FARM_ASK = ('농가별 입력은 ‘농가 A: 저장조 유입 TAN 800kg-N/년, 기준 반출 간격 14일, 유효 저장용량 70m³, '
            '하루 분뇨 유입량 4m³/일, 무덮개 일 손실률 4%/일, 현재 덮개 상대 손실계수 100%, '
            '신규 덮개 상대 손실계수 35%’ 형식으로 알려주세요. 위 숫자는 입력 예시입니다.')
SPECIAL = {
    'mode':'검토 항목','region_name':'검토 지역','hydraulic':'저장 운전 조건','equal_cost':'비용 비교 조건',
}


def relevant(values):
    return GROUPS.get(values.get('mode'), ())


def _ask(key):
    label, unit = INPUTS[key]
    if key == 'current':
        return '현재 덮개가 없으면 상대 손실계수 100%로 입력할 수 있습니다. 이미 덮개가 있다면 무덮개 대비 손실계수(%)를 알려주세요.'
    if key == 'new':
        return '신규 덮개의 무덮개 대비 상대 손실계수(%)를 알려주세요. 예를 들어 손실이 30% 줄면 계수는 70%입니다.'
    return f'{label} 값을 {unit} 단위로 알려주세요.'


def _prompt(fields, work):
    mode = fields['mode']
    if mode == 'evidence':
        return None,None
    if mode in ('rank','cover'):
        if mode=='rank' and not fields.get('equal_cost'):
            return 'equal_cost','같은 사업비 기준으로 농가별 감축량을 비교할까요? 비용이 같으면 ‘설치 비용은 같습니다’라고 알려주세요.'
        if mode=='cover' and 'farms' not in fields:
            return 'farms','덮개를 설치할 대상 농가는 몇 곳인가요?'
        if fields.get('hydraulic') != 'complete':
            return 'hydraulic',PARTIAL_ASK if fields.get('hydraulic') else HYDRAULIC_ASK
        if not work['complete']:
            for site in work['sites']:
                if site['missing']:
                    label,unit = INPUTS[site['missing'][0]]
                    return 'site',f'농가 {site["code"]}의 {label}({unit})을 알려주세요. ‘농가 {site["code"]}: {label} …’처럼 기존 행을 이어서 채울 수 있습니다.'
            if mode=='cover' and (blocked:=next((site for site in work['sites'] if site.get('fits') is False),None)):
                return 'site',f'농가 {blocked["code"]}의 유효 용량을 초과합니다. 실제 반출 간격, 하루 유입량 또는 유효 용량을 확인해 주세요.'
            return 'site',FARM_ASK
        return None,None
    if mode == 'interval':
        for key in ('days_a','days_b'):
            if key not in fields:
                return key,_ask(key)
    if mode == 'stages':
        if 'barn_tan' not in fields and 'animal_input' not in work and 'tan' not in fields:
            return 'barn_tan','축사 단계 유입 TAN(kg-N/년)이나 저장조 유입 TAN(kg-N/년)을 먼저 알려주세요.'
        if ('barn_tan' in fields or 'animal_input' in work) and 'barn_loss' not in fields:
            return 'barn_loss',_ask('barn_loss')
    if fields.get('hydraulic') != 'complete':
        return 'hydraulic',PARTIAL_ASK if fields.get('hydraulic') else HYDRAULIC_ASK
    keys = ('tan','loss_rate','current','new') if mode == 'interval' else ('days_a','loss_rate','current','haul_loss')
    for key in keys:
        if key not in fields:
            return key,_ask(key)
    if {'capacity','inflow'} & fields.keys() and not {'capacity','inflow'} <= fields.keys():
        key = 'capacity' if 'capacity' not in fields else 'inflow'
        return key,_ask(key)
    if mode=='stages' and 'barn' not in work:
        return 'barn_tan',_ask('barn_tan')
    return None,None


def try_respond(previous, text, regions, *, config=None, context_question=None, deferred_inputs=None):
    from .conversation import new_state

    if RESET.search(text):
        return None
    previous = previous or new_state()
    active = bool(previous.get('route')==KIND and previous.get('fields',{}).get('mode'))
    start = opening(text, active)
    goals,parts = (split_followup(text,PURPOSE_TARGETS,new_project=not active,review_plan=active and has_review_plan(previous),
                                  review_choices=previous.get('purpose_options',{}).values())
                   if active or names_project(text) else ((),[]))
    if not (active or start or goals):
        return None
    old = previous['fields'] if active else {}
    pending = (previous.get('clarification') or {}).get('field') if active else None
    region, region_issue = resolve(text, regions)
    region_reply = region and is_region_reply(text,region,regions)
    changed = region and old.get('region') not in (None,region)
    if active and not (region_issue or changed):
        if advanced := finish_and_advance(previous,text,regions,try_respond,config=config,targets=PURPOSE_TARGETS,
                                           titles=TITLES,relevant=relevant):
            return advanced
    confirmed = held = None
    sequence = ()
    if (active or goals) and not (region_issue or changed):
        if active and goals:
            start = opening(goals[0],active)
        start,confirmed,held,sequence = followup_purpose(previous,text,start,PURPOSE_TARGETS,TITLES,GUIDANCE,config,
                                                         goals=goals,active=active)
    questions = []
    try:
        extraction_fields = {**old,'mode':start[0]} if old and start else old
        proposed,edits,questions = followup_fields(
            previous,text,goals,parts,regions,extraction_fields,extract,pending,
            new_scope=not active or changed,deferred_inputs=deferred_inputs,
        ) if text!=REPLAY else ({},{},[])
        merge_relative(proposed,edits,questions,previous,reset=not active or changed)
    except ValueError as error:
        proposed, message = {}, str(error)
    else:
        message = None
    if held:
        proposed.pop('mode',None)
        if active and not proposed and not message and not questions:
            return held
    elif start:
        proposed['mode'] = proposed_purpose(start,confirmed,sequence,text)
    if not (start or proposed or message or questions or region_reply or text == REPLAY):
        if active and old['mode']=='cover' and re.search(r'저장\s*조.{0,8}용량',text) and re.search(r'계산|산정',text):
            detail = ('저장조 용량과 분뇨 유입량으로 반출 주기 동안 저장이 가능한지 확인할 수 있습니다. '
                      '암모니아 배출 질량에는 저장조 유입 TAN, 반출 간격, 무덮개 손실률과 덮개별 상대계수도 필요합니다.')
            pending_message = (previous.get('clarification') or {}).get('prompt')
            return retain_turn(previous,text,'\n\n'.join(part for part in (detail,pending_message) if part))
        return hold_input(previous,text,regions) if active else None
    snapshot = deepcopy(previous or new_state())
    fields = deepcopy(old) if not changed else {'mode':old['mode']}
    if start:
        fields.setdefault('mode',start[0])
    question = context_question or ((snapshot['question']+'\n' if old and not changed else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=deepcopy(fields),revision=snapshot['revision']+1,
                 history=snapshot['history'],question=question,
                 messages=[*snapshot['messages'][-38:],dict(role='user',content=text)])

    def reply(body, field=None, prompt=None, preserve=False):
        if preserve:
            state['fields'] = deepcopy(old)
            preserve_questions(state,snapshot)
        if preserve and snapshot.get('result'):
            state.update(result=snapshot['result'],result_revision=result_revision(snapshot),question=snapshot['question'])
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=clarification_choices(state),
                                          reason='현장과 계산의 기간 및 단위를 맞춥니다.')
            if field:
                state['clarification']['field'] = field
            if state.get('purpose_kind')!='next':
                state['view_request'] = '대화'
        state['messages'].append(dict(role='assistant',content=body))
        return state

    if message or region_issue:
        prompt = message or str(region_issue)
        return reply(prompt,pending,prompt,preserve=active)
    if region:
        name = next(row['name'] for row in regions if row['code']==region)
        fields.update(region=region,region_name=name)
        if quote:=next((word for word in reversed(name.split()) if word in text),None):
            proposed['region_name'] = dict(key='region_name',label='검토 지역',value=name,quote=quote)
    for key, item in proposed.items():
        item['label'] = SPECIAL.get(key,item['label'])
        if key.startswith('sites.'):
            _, code, field = key.split('.')
            if field in SITE_INPUTS:
                fields.setdefault('sites',{}).setdefault(code,{})[field] = item['value']
        else:
            fields[key] = item['value']
    model_fields = calculation_inputs(fields,questions)
    try:
        validate_fields(model_fields)
        if any(item['quote'] not in text for item in proposed.values()):
            raise ValueError('이번 문장에서 항목과 단위를 함께 확인해 주세요.')
        verified = verify_fields(text,proposed,
                                 '농가별 범위와 날짜·단위를 원문대로 유지합니다. 반출 간격과 연간 질소량, 저장조와 운반을 구분하세요.',
                                 config,confirmed)
        computed = assess(model_fields)
    except (ValueError, ProviderError) as error:
        numeric = [key for key in proposed if key in INPUTS]
        if isinstance(error,ProviderError):
            state.update(interpreter='llm_rejected',
                         extraction=dict(message=text,interpreter='llm_rejected',failure_code=error.code,
                                         read_only=True,applied_fields={}))
            prompt = 'AI가 이번 조건을 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.'
        else:
            prompt = str(error)
        return reply(prompt,numeric[0] if len(numeric)==1 else pending,prompt,preserve=active)
    archive_result(snapshot)
    state.update(fields=fields,history=snapshot['history'])
    if verified:
        values = {item['key']:item['value'] for item in verified}
        state.update(interpreter='compatible_llm',extraction=dict(message=text,interpreter='compatible_llm',
                     ai_updates=values,applied_fields=values,
                     proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                     status='accepted',reason='검토 조건을 원문에서 확인') for item in verified]))
    record_edits(state,proposed,edits,snapshot,questions)
    field,prompt = _prompt(model_fields,computed)
    field,prompt = defer_questions(state,previous,questions,held,field,prompt,selected=start[0] if start else None,
                                   reset=not active or changed,sequence=sequence)
    if state.get('purpose_unselected') or held and not active:
        return reply(prompt,field,prompt)
    result = build(model_fields,question,None if state.get('purpose_kind')=='next' else prompt)
    content = [GUIDANCE[fields['mode']]] if start or not result['summary'] else []
    if active and not changed and old.get('mode') != fields['mode']:
        content.insert(0,f'이번 검토는 **{TITLES[fields["mode"]]}**입니다. 해당 단계에 쓸 기존 조건을 이어갑니다.')
    if result['summary']:
        state['result'] = result
        content.append(result['summary'])
    if prompt:
        content.append(prompt)
    return reply('\n\n'.join(content),field,prompt)
