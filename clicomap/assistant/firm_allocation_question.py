"""Keep equity, applicant grouping, and pollutant targets on one conversation route."""

from copy import deepcopy

from clicomap.planning.firm_allocation import assess,update
from clicomap.reporting.firm_allocation import GUIDANCE,KIND,build,n

from .conversation_state import archive_result
from .firm_allocation_intake import NEW,extract,follows,starts
from .provider import ProviderError
from .region_intake import is_region_reply,resolve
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
            state['clarification']=dict(prompt=prompt,choices=[],reason='업체 식별, 배분율의 분모, 비용 범위와 가동 기간을 확인합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if problem:
        return reply(str(problem),str(problem))
    try:
        items=extract(text,opening=opening)
        area={}
        if region:
            name=next(row['name'] for row in regions if row['code']==region)
            quote=next((part for part in reversed(name.split()) if part in text),None)
            if quote:
                items['region_name']=dict(key='region_name',label='평가 지역',value=name,quote=quote)
            area=dict(region=region,region_name=name)
        moved=bool(confirmed.get('region') and region and region!=confirmed['region'])
        if not items:
            raise ValueError('바꿀 업체·사업 또는 제약의 항목과 단위를 알려주세요.')
        changes={key:row['value'] for key,row in items.items() if key!='protected_context'}
        fields=update({} if moved else confirmed,{**changes,**area})
        if 'normalization' in changes:
            fields['intent']='normalization'
        elif 'review_targets' in changes or any(key.startswith('target:') for key in changes):
            fields['intent']='targets'
        elif set(changes)-{'region_name'}:
            fields.pop('intent',None)
        selected=select(text,list(items.values()),'보호 배분의 분모와 비용 범위, 업체별 합산 상한, 사업의 물질별 감축 원 단위와 가동시간을 구분하세요.',
                        config) if config is not None else []
        work=assess(fields)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 이번 변경을 확인하지 못했습니다. 이전 조건은 기록에 보관했습니다.','바꿀 조건과 단위를 다시 알려주세요.')
    except ValueError as error:
        return reply(str(error),str(error))
    state['fields']=fields
    if moved:
        state['question']=text
    if selected:
        values={row['key']:row['value'] for row in selected}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='업체·사업과 수치 단위를 원문에서 확인') for row in selected])
    result=build(fields,state['question'],work=work)
    answers=[]
    if work['plans']:
        state['result']=result
        answers.append(result['summary'])
    elif opening and 'share' in fields:
        answers.append('소규모 업체에 최소 **'+n(fields['share'])+'%**를 배분하는 조건을 기록했습니다.')
    if 'firm_cap' in changes:
        answers.append('같은 업체의 사업을 합산해 지원금 상한 **'+n(fields['firm_cap'])+'원**을 적용합니다.')
    if 'normalization' in changes:
        answers.append(' '.join(GUIDANCE))
    if 'priority' in changes and not work['plans']:
        answers.append(fields['priority']+' 우선안을 비교하겠습니다.')
    prompt='\n\n'.join(work['questions']) or None
    if prompt:
        answers.append(prompt)
    return reply('\n\n'.join(answers) or result['summary'],prompt)
