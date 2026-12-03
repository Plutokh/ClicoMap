"""Route shared feeder discussions to one validated physical and budget record."""

from copy import deepcopy

from clicomap.planning.shared_power import assess,update
from clicomap.reporting.shared_power import EVIDENCE,KIND,build,n

from .conversation_state import archive_result
from .provider import ProviderError
from .region_intake import is_region_reply,resolve
from .shared_power_intake import NEW,extract,follows,starts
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
            state['clarification']=dict(prompt=prompt,choices=[],reason='시간대별 kW 한도와 접속 상한, 증분 전력 비용을 확인합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if problem:
        return reply(str(problem),str(problem))
    try:
        items=extract(text,opening=opening)
        geographic={}
        if region:
            area=next(row['name'] for row in regions if row['code']==region)
            quote=next((part for part in reversed(area.split()) if part in text),None)
            if quote:
                items['region_name']=dict(key='region_name',label='전력 설비 지역',value=area,quote=quote)
            geographic=dict(region=region,region_name=area)
        moved=bool(confirmed.get('region') and region and region!=confirmed['region'])
        if not items:
            raise ValueError('바꿀 값의 시간대와 단위를 알려주세요. 예를 들어 “낮 변경 단가 600원/kWh”처럼 입력할 수 있습니다.')
        changes={key:row['value'] for key,row in items.items() if key!='shared_supply'}
        if any(key.endswith(':changed') for key in changes):
            changes.setdefault('intent','tariff')
            changes['demand_review']=False
        fields=update({} if moved else confirmed,{**changes,**geographic})
        selected=select(text,list(items.values()),'같은 수전 기기의 지역, 시간대, 최대 kW·에너지 kWh, 선박 동시 접속 제한, 요금과 예산을 구분하세요.',
                        config) if config is not None else []
        work=assess(fields)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 이번 변경을 확인하지 못했습니다. 이전 조건은 기록에 보관했습니다.','바꿀 항목을 시간대와 단위로 알려주세요.')
    except ValueError as error:
        return reply(str(error),str(error))
    state['fields']=fields
    if moved:
        state['question']=text
    if selected:
        values={row['key']:row['value'] for row in selected}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='원문과 단위가 일치하는 접속 조건') for row in selected])
    result=build(fields,state['question'],work=work)
    answers=[]
    if work['computed']:
        state['result']=result
        answers.append(result['summary'])
    elif opening:
        answers.append('시간대별 기존 부하와 선박·차량의 추가 kW를 더해 인입 한도부터 확인합니다.')
    for slot,title in (('day','낮'),('night','야간')):
        if slot+':ship_cap' in changes:
            answers.append(f'{title} 선박 동시접속을 **최대 {n(fields[slot+":ship_cap"])}척**으로 적용합니다.')
    if changes.get('intent')=='evidence':
        answers.append(' '.join(EVIDENCE[:2]))
    if changes.get('intent')=='capacity' and work['plans']:
        plan=work['plans'].get('changed',work['plans']['reference'])
        answers.append(f"{plan['label']} 조합의 필요 인입은 낮 **{n(plan['peaks']['day'])}kW**, 야간 **{n(plan['peaks']['night'])}kW**입니다.")
    prompts=work['questions']
    if fields.get('intent')=='capacity' and not work['plans'] and work['computed']:
        prompts=[q for q in prompts if '전력 정보' in q or '한도' in q or '겹치' in q]
    prompt='\n\n'.join(prompts) or None
    if prompt:
        answers.append(prompt)
    return reply('\n\n'.join(answers) or result['summary'],prompt)
