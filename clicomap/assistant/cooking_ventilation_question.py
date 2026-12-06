"""Keep cooking equipment comparisons in their verified evidence boundaries."""

from copy import deepcopy

from clicomap.planning.cooking_ventilation import GROUP_INPUTS, GROUPS, INPUTS, calculate
from clicomap.reporting.cooking_ventilation import KIND, build

from .conversation_state import archive_result, result_revision
from .cooking_ventilation_intake import BARE_AMOUNT, FOLLOWUP, REPLAY, RESET, extract, opening, short_reply
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


GUIDANCE = {
    'rank':'신청 업소 수와 그룹 전체 조리시간의 순위를 먼저 비교합니다. 같은 입경의 발생률과 전체 감축률이 있으면 감축량 순위도 보여드립니다.',
    'service':'점검 간격을 열화량으로 바로 환산할 수는 없습니다. 청소·교체를 그대로 두는 점검인지, 효율이 복원되는 관리인지 먼저 확인합니다.',
    'duct':'배기덕트 한 건은 해당 장치와 조리 조건의 자료입니다. 다른 매장 적용 전 조리 방식과 풍량, 후드 포집범위를 맞춰야 합니다. 들어온 자료로 이 지점의 농도와 질량률을 따로 계산합니다.',
    'evidence':'민원 접수기록과 시행 전후 실외 PM 관측을 한 화면에 별도로 배치합니다. 비교 조건이 확인되면 각 지표의 전후 차를 계산합니다.',
}
FIELD_LABELS = {'mode':'검토 항목','include_afternoon':'오후 영업 그룹 분리','action':'관리 내용',
                'pollutant':'입경','paired_duct':'덕트 시료 비교 조건','region_name':'검토 지역',
                'comparable_complaints':'민원 집계 범위·기준','paired_ambient':'실외 위치·방법·평균시간'}


def relevant(fields):
    mode=fields.get('mode')
    if mode=='rank':
        groups=list(GROUPS) if fields.get('include_afternoon') else list(GROUPS)[:2]
        return tuple(group+'_'+item for item in GROUP_INPUTS for group in groups)
    return {'service':('months_a','months_b','fresh_pct','tested_month','tested_pct','inlet_kg'),
            'duct':('duct_a','duct_b','flow_a','flow_b'),
            'evidence':('complaints_a','complaints_b','days_a','days_b','ambient_a','ambient_b')}.get(mode,())


def _next(f):
    mode=f['mode']
    if mode=='service':
        prerequisites=('months_a','months_b','action')
        if f.get('action')=='restore':
            prerequisites+=('fresh_pct','tested_month','tested_pct','pollutant','inlet_kg')
    elif mode=='rank':
        inputs=relevant(f)
        prerequisites=tuple(key for key in inputs if key.endswith(('_shops','_hours')))+('pollutant',)+tuple(
            key for key in inputs if key.endswith(('_rate','_removed')))
    elif mode=='duct':
        prerequisites=('pollutant','duct_a','flow_a','duct_b','flow_b','paired_duct')
    else:
        prerequisites=('complaints_a','complaints_b','days_a','days_b','comparable_complaints',
                       'pollutant','ambient_a','ambient_b','paired_ambient')
    prompts={
        'action':'청소·교체 일정은 그대로 두고 점검만 바꾸나요, 아니면 매번 청소·교체해서 초기 효율이 복원되나요?',
        'pollutant':'같은 입경으로 비교할 PM2.5, PM10, TSP 중 하나를 알려주세요.',
        'paired_duct':'상류와 하류를 같은 조리·운전 조건에서 측정했나요? 같다면 ‘상하류 같은 조리 조건’이라고 알려주세요.',
        'comparable_complaints':'전후 민원의 접수 범위와 집계 기준이 같은가요? 같다면 ‘전후 민원 집계 범위와 기준 동일’이라고 알려주세요.',
        'paired_ambient':'전후 실외 측정 위치·방법·평균시간이 같은가요? 같다면 ‘전후 실외 위치와 방법 및 평균시간 동일’이라고 알려주세요.',
    }
    for key in prerequisites:
        if key not in f:
            if key in prompts:
                return key,prompts[key]
            name,unit=INPUTS[key]
            return key,f'{name} 값을 {unit} 단위로 알려주세요.'
    return None,None


def try_respond(previous, text, regions, *, config=None):
    from .conversation import new_state

    previous=previous or {}
    active=previous.get('route')==KIND and not RESET.search(text)
    start=opening(text,continuation=active) if not RESET.search(text) else None
    if not active and not start:
        return None
    old=previous['fields'] if active else {}
    pending=(previous.get('clarification') or {}).get('field') if active else None
    region,issue=resolve(text,regions)
    region_reply=region and is_region_reply(text,region,regions)
    wrong_unit=pending in INPUTS and short_reply(text,pending) is None and BARE_AMOUNT.fullmatch(text)
    try:
        parsed=extract(text,pending,old) if text!=REPLAY else {}
    except ValueError as exc:
        parsed,error={},str(exc)
    else:
        error=None
    if not (start or parsed or text==REPLAY or region_reply or wrong_unit or error or active and FOLLOWUP.search(text)):
        return None
    snapshot=deepcopy(previous or new_state())
    changed=bool(region and old.get('region') and region!=old['region'])
    state=new_state()
    state.update(route=KIND,fields=deepcopy(old),revision=snapshot['revision']+1,history=snapshot['history'],
                 question=((snapshot['question']+'\n' if old and not changed else '')+text)[-4000:],
                 messages=[*snapshot['messages'][-38:],dict(role='user',content=text)])

    def reply(content, field=None, prompt=None, preserve=False):
        if preserve and snapshot.get('result'):
            state.update(result=snapshot['result'],result_revision=result_revision(snapshot),question=snapshot['question'])
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='같은 장치·입경·시간 범위에서 비교합니다.')
            if field:
                state['clarification']['field']=field
            state['view_request']='대화'
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if error or issue or wrong_unit:
        prompt=previous['clarification']['prompt'] if wrong_unit else error or str(issue)
        return reply(prompt,pending,prompt,preserve=active)
    if region:
        name=next(row['name'] for row in regions if row['code']==region)
        if quote:=next((word for word in reversed(name.split()) if word in text),None):
            parsed['region_name']=dict(key='region_name',label='검토 지역',value=name,quote=quote)
    fields={} if changed else dict(old)
    fields.setdefault('mode',start or old.get('mode'))
    split='include_afternoon' in parsed and not fields.get('include_afternoon') and any(
        key.startswith(('bakery_','fryer_')) for key in fields)
    species_change='pollutant' in parsed and fields.get('pollutant') not in (None,parsed['pollutant']['value'])
    if split:
        fields={key:value for key,value in fields.items() if not key.startswith(('bakery_','fryer_'))}
    if species_change:
        mass_keys={'duct_a','duct_b','flow_a','flow_b','paired_duct','ambient_a','ambient_b','paired_ambient',
                   'fresh_pct','tested_month','tested_pct','inlet_kg'}
        fields={key:value for key,value in fields.items() if key not in mass_keys and not key.endswith(('_removed','_rate'))}
    fields.update({key:item['value'] for key,item in parsed.items()})
    if region:
        fields.update(region=region,region_name=name)
    for key,item in parsed.items():
        item['label']=FIELD_LABELS.get(key,item['label'])
    try:
        verified=select(text,list(parsed.values()),
                        '업소 수와 곳당 시간, 점검과 세척에 의한 효율 복원, 덕트와 실외 농도, 민원 기록을 구분합니다.',
                        config) if config is not None and parsed else []
        calculate(fields)
    except (ValueError,ProviderError) as exc:
        keys=[key for key in parsed if key in INPUTS]
        field=keys[0] if len(keys)==1 else pending
        if isinstance(exc,ProviderError):
            state['interpreter']='llm_rejected'
            state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=exc.code,read_only=True,applied_fields={})
            prompt='AI가 이번 조건을 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.'
        else:
            prompt=str(exc)
        return reply(prompt,field,prompt,preserve=active)
    archive_result(snapshot)
    state.update(fields=fields,history=snapshot['history'])
    if verified:
        values={item['key']:item['value'] for item in verified}
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',
                                                reason='원문에서 적용 대상을 확인') for item in verified])
    field,prompt=_next(fields)
    result=build(fields,state['question'],prompt)
    parts=[GUIDANCE[fields['mode']]] if start or not result['metrics'] else []
    if 'include_afternoon' in parsed:
        parts.append('오후 영업이 많은 점포를 별도 그룹으로 추가했습니다. 제과점·튀김점과 업소를 중복 집계하지 않습니다.')
        if split:
            parts.append('기존 업소 그룹의 범위가 바뀌어 그룹별 입력을 재확인합니다.')
    if species_change:
        parts.append('입경이 바뀌어 같은 입경에 적용할 농도·발생률·효율을 다시 확인합니다.')
    if fields['mode']=='duct' and fields.get('paired_duct') is False:
        parts.append('상류·하류의 조리 조건이 달라 각각의 측정값만 보여드립니다.')
    if fields['mode']=='evidence' and fields.get('paired_ambient') is False:
        parts.append('전후 실외 관측 조건이 달라 각각의 측정값만 보여드립니다.')
    if fields['mode']=='evidence' and fields.get('comparable_complaints') is False:
        parts.append('민원 접수 범위나 집계 기준이 달라 기간별 건수와 일평균을 각각 보여드립니다.')
    if result['metrics']:
        parts.append(result['summary'])
        state['result']=result
    if prompt:
        parts.append(prompt)
    return reply('\n\n'.join(parts),field,prompt)
