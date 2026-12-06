"""Support follow-up questions about the same two-city equipment project."""

from copy import deepcopy
import re

from clicomap.planning.shared_asset import assess, update
from clicomap.reporting.shared_asset import KIND, build, n, ready, source_reply

from .conversation_state import archive_result
from .provider import ProviderError
from .shared_asset_intake import NEW, extract, follows, municipalities, starts
from .source_selection import select


def try_respond(previous,text,regions,*,config=None):
    previous=previous or {}
    active=previous.get('route')==KIND and not NEW.search(text)
    opening=starts(text)
    if not (active or opening):
        return None

    from .conversation import new_state

    old=deepcopy(previous or new_state())
    archive_result(old)
    base=old['fields'] if active else {}
    try:
        matches=municipalities(text,regions,opening=opening)
    except ValueError as error:
        matches=[]
        municipality_error=str(error)
    else:
        municipality_error=None
    if not (opening or follows(text) or matches):
        return None
    state=new_state()
    state.update(route=KIND,fields=deepcopy(base),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if base else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(content,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='비용 부담과 실제 작업·공차 이동이 발생한 지역을 각각 확인합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if municipality_error:
        return reply(municipality_error,municipality_error)
    try:
        if len(matches)>2:
            raise ValueError('공동 운행을 정산할 두 지역을 골라 주세요. 관할 밖 구간은 공차 거리로 입력할 수 있습니다.')
        found={row['code']:(row,quote) for row,quote in matches}
        previous_areas={row['code'] for key in ('area_a','area_b') if (row:=base.get(key))}
        moved=len(found)==2 and bool(previous_areas-set(found)) and opening
        frame={} if moved else base
        geo={}
        references={}
        for key in ('area_a','area_b'):
            if key in frame and (match:=found.pop(frame[key]['code'],None)):
                references[key]=match
        for key,match in zip((key for key in ('area_a','area_b') if key not in frame),found.values()):
            geo[key]=match[0]
            references[key]=match
        if not active and opening and not references:
            return reply('어느 두 시군구가 장비를 함께 운영하나요?','참여하는 두 지역의 이름을 알려주세요.')
        if len(previous_areas)==2 and len(found)>0 and not moved:
            raise ValueError('앞선 공동사업의 두 지역과 다른 곳이 포함됐습니다. 이동 거리라면 관할 밖 구간으로, 새 공동사업이면 두 지역을 함께 알려주세요.')
        items=extract(text,{**frame,**geo})
        for key,(row,quote) in references.items():
            items[key]=dict(key=key,value=row['name'],label='공동사업 참여 도시',quote=quote)
        if not items:
            raise ValueError('운영 기간, 어느 도시의 비용 또는 어느 차고지의 공차 이동인지 알려주세요.')
        changes={key:row['value'] for key,row in items.items() if key not in ('area_a','area_b')}
        if 'intent' not in changes:
            fiscal={'common','direct_a','direct_b','share_a','travel_mode','travel_payer','travel_rate'}
            if changes.keys() & fiscal:
                changes['intent']='cost'
            elif any(key.startswith(('current:','alternative:','work_','avoided_')) or key=='asset' for key in changes):
                changes['intent']='depot'
        fields=update(frame,{**changes,**geo})
        selected=select(text,list(items.values()),
                        '공동비와 도시별 직접비, 차고지별 작업·공차 거리, 행정구역과 배출 단위를 원문과 대조하세요.',
                        config) if config is not None else []
        work=assess(fields)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 변경 조건을 확인하지 못했습니다. 이전 결과는 기록에서 볼 수 있습니다.',
                     '적용할 도시·차고지와 단위를 다시 알려주세요.')
    except ValueError as error:
        return reply(str(error),str(error))

    state['fields']=fields
    if moved:
        state['question']=text
    if selected:
        applied={row['key']:row['value'] for row in selected}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='참여 도시·비용·작업 및 이동 구간과 단위를 원문에서 확인') for row in selected])
    answers=[]
    if ready(work,fields):
        result=build(fields,state['question'],work=work)
        state['result']=result
        answers.append(result['summary'])
    elif opening:
        answers.append('도시별 부담, 작업 지역의 재비산 PM10 감축, 차고지에서 이동할 때의 배출을 따로 비교합니다.')
    if 'share_a' in changes:
        a=fields.get('area_a',{}).get('short','첫 도시')
        b=fields.get('area_b',{}).get('short','둘째 도시')
        answers.append(f'공동비는 {a} {n(fields["share_a"])}%, {b} {n(100-fields["share_a"])}%로 나눕니다.')
    if fields.get('intent')=='source':
        answers.append(source_reply(fields))
    if re.search(r'수혜|노출|농도|주민',text) and fields.get('intent')=='depot':
        answers.append('청소 서비스 지역과 이동 배출이 생기는 지역을 각각 보여드립니다. 주민 농도 변화는 측정·확산과 인구 자료가 필요합니다.')
    prompt='\n\n'.join(work['questions']) or None
    if prompt:
        answers.append(prompt)
    return reply('\n\n'.join(answers) or '도시별 비용과 작업 조건을 확인하고 있습니다.',prompt)
