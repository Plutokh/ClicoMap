"""Keep overlapping controls and operating restrictions in the same conversation."""

from copy import deepcopy

from clicomap.planning.shared_stack import assess,update
from clicomap.reporting.shared_stack import EVIDENCE,KIND,build

from .conversation_state import archive_result
from .provider import ProviderError
from .region_intake import is_region_reply,resolve
from .shared_stack_intake import NEW,extract,follows,starts
from .source_selection import select


def try_respond(previous,text,regions,*,config=None):
    previous=previous or {}
    active=previous.get('route')==KIND and not NEW.search(text)
    opening=starts(text)
    if not (active or opening):
        return None
    region,problem=resolve(text,regions)
    if not (opening or follows(text) or region and is_region_reply(text,region,regions)):
        return None
    from .conversation import new_state

    old=deepcopy(previous or new_state())
    archive_result(old)
    confirmed=old['fields'] if active else {}
    state=new_state()
    state.update(route=KIND,fields=deepcopy(confirmed),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if confirmed else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(content,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='같은 배출구·물질·기간의 배출량과 공통 대상, 가동 방식을 확인합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if problem:
        return reply(str(problem),str(problem))
    try:
        items=extract(text,opening=opening)
        geographic={}
        if region:
            area=next(row['name'] for row in regions if row['code']==region)
            raw=next((part for part in reversed(area.split()) if part in text),None)
            if raw:
                items['region_name']=dict(key='region_name',label='평가 지역',value=area,quote=raw)
            geographic=dict(region=region,region_name=area)
        moved=bool(confirmed.get('region') and region and region!=confirmed['region'])
        if not items:
            raise ValueError('바꿀 값을 항목과 단위로 알려주세요. 예를 들어 “공통 대상 60%” 또는 “연료 전환 먼저”처럼 적을 수 있습니다.')
        changes={key:row['value'] for key,row in items.items() if key!='shared_review'}
        fields=update({} if moved else confirmed,{**changes,**geographic})
        if 'compare_orders' not in changes and changes.keys()&{'operation','order'}:
            fields.pop('compare_orders',None)
        if 'review_evidence' not in changes and changes.keys()-{'region_name'}:
            fields.pop('review_evidence',None)
        selected=select(text,list(items.values()),'같은 배출원, 원료 처리량, 기준·상한 질량, 대상 비중과 감축률, 순서, 단독·교대·병행 여부를 구분하세요.',
                        config) if config is not None else []
        work=assess(fields)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 이번 조건을 확인하지 못했습니다. 이전 계산은 기록에 보관했습니다.','바꿀 항목과 단위를 다시 알려주세요.')
    except ValueError as error:
        return reply(str(error),str(error))
    state['fields']=fields
    if moved:
        state['question']=text
    if selected:
        values={row['key']:row['value'] for row in selected}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='원문과 단위를 확인한 배출 조건') for row in selected])
    result=build(fields,state['question'],work=work)
    answers=[]
    if work['computed']:
        state['result']=result
        answers.append(result['summary'])
    elif opening or 'shared_review' in items:
        answers.append('공통 대상의 배출은 첫 조치 뒤 남은 양에 다음 감축률을 적용합니다.')
    if 'review_evidence' in changes:
        answers.append(' '.join(EVIDENCE[:2]))
    if not work['computed'] and 'compare_orders' in changes:
        answers.append('두 순서의 총감축과 조치별 기여를 대조합니다. 연료를 바꾼 뒤 방지시설 효율도 달라진다면 해당 후속 감축률을 알려주세요.')
    if 'same_throughput' in changes and fields['same_throughput']:
        answers.append('기준과 대안의 원료 처리량을 같게 두겠습니다.')
    prompt='\n\n'.join(work['questions']) or None
    if prompt:
        answers.append(prompt)
    return reply('\n\n'.join(answers) or result['summary'],prompt)
