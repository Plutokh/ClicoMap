"""Carry both jurisdictions through local extraction and verified AI confirmation."""

from copy import deepcopy

from clicomap.data_access.boundary_traffic import observations
from clicomap.planning.boundary_traffic import assess, day_label, update
from clicomap.reporting.boundary_traffic import DEDUP_TEXT, KIND, build, n

from .boundary_traffic_intake import NEW, extract, follows, places, starts
from .conversation_state import archive_result
from .provider import ProviderError
from .source_selection import select


def try_respond(previous, text, regions, *, config=None):
    previous=previous or {}
    active=previous.get('route')==KIND and not NEW.search(text)
    opening=starts(text)
    if not (active or opening):
        return None
    other_request=active and not opening and not follows(text)
    if other_request and not any(text.rstrip('.!?') in (old['short'],old['short'][:-1],old['short']+'요')
                                 for side in ('a','b') if (old:=previous['fields'].get(side))):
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
            state['clarification']=dict(prompt=prompt,choices=[],reason='두 지역, 방향과 우회 시나리오의 원문 조건을 확인합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    try:
        matches=places(text,regions,opening=opening)
        if len(matches)>2:
            raise ValueError('두 지역을 한 쌍씩 선택해 주세요. 어느 두 지역의 경계를 비교할까요?')
        values={row['code']:(row,quote) for row,quote in matches}
        current={value['code'] for side in ('a','b') if (value:=confirmed.get(side))}
        moved=len(values)==2 and bool(current-set(values))
        base={} if moved else confirmed
        geo={}
        quoted={}
        for side in ('a','b'):
            if side in base:
                pair=values.pop(base[side]['code'],None)
                if pair:
                    quoted[side]=pair
        for side,pair in zip((side for side in ('a','b') if side not in base),values.values()):
            geo[side],_=pair
            quoted[side]=pair
        if len(current)==2 and len(values)==1 and not moved and opening and not quoted:
            raise ValueError('기존 두 지역과 다른 곳이 나왔습니다. 비교할 두 지역을 모두 알려주세요.')
        items=extract(text,{**base,**geo})
        for side,(row,quote) in quoted.items():
            items['area_'+side]=dict(key='area_'+side,value=row['name'],label='경계 '+('첫 지역' if side=='a' else '둘째 지역'),quote=quote)
        if not items:
            raise ValueError('방향과 시행 조건을 함께 알려주세요. 예: 평가 3일, 물질 NOx 또는 정방향 공동: 취소 10%, 우회 20%.')
        changes={key:row['value'] for key,row in items.items() if key not in ('area_a','area_b')}
        fields=update(base,{**changes,**geo})
        if 'intent' not in changes and any(key.startswith(('forward:','reverse:')) or key in ('days','species','pause_area','clear_pause') for key in changes):
            fields.pop('intent',None)
        if 'direction_split' in changes and 'intent' not in changes:
            fields['intent']='directions'
        selected=select(text,list(items.values()),
                        '두 지역 이름, 대상 통행, 방향과 경로, 단독·공동 시행, 중단 지역과 날짜, 금액과 관측 근거를 구분하세요.',
                        config) if config is not None else []
        work=assess(fields)
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 변경 조건을 확인하지 못했습니다. 이전 계산은 기록에서 볼 수 있습니다.',
                     '적용할 지역·방향·변경 값과 단위를 다시 알려주세요.')
    except ValueError as error:
        return reply(str(error),str(error))

    state['fields']=fields
    if moved:
        state['question']=text
    if selected:
        applied={row['key']:row['value'] for row in selected}
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='해당 지역·방향·실행안의 원문과 단위를 확인') for row in selected])
    observed=observations(fields)
    result=build(fields,state['question'],work=work,observed=observed)
    answers=[]
    if work['plans'] or observed:
        state['result']=result
        answers.append(result['summary'])
    elif opening:
        answers.append('첫 지역 단독 시행과 두 지역 공동 시행에서 방향별 우회 통행·직접 배출을 비교합니다.')
    if 'direction_split' in changes:
        answers.append('같은 도로도 두 방향을 따로 계산합니다.')
    if fields.get('intent')=='dedup':
        answers.append(DEDUP_TEXT)
    if fields.get('intent')=='cost' and work['plans']:
        case=work['focus']
        cost=work['plans'][case]['cost']
        if cost['total'] is not None:
            burdens=[fields[side]['short']+' '+(n(value)+'원' if value is not None else '분담액 확인 필요')
                     for side,value in cost['total_by_area'].items()]
            answers.append(day_label(fields,case)+'의 지출 · '+' · '.join(burdens)+' · 합계 **'+n(cost['total'])+'원**.')
    prompts=list(work['questions'])
    if fields.get('pause_days') and not fields.get('pause_area') and not any('단속을 쉬나요' in item for item in prompts):
        prompts.insert(0,'어느 지역이 단속을 쉬나요? 중단하지 않는 지역은 그날 계속 시행합니다.')
    if fields.get('intent')=='cost' and not any('직접 단속비' in item for item in prompts) and not work['plans']:
        prompts.insert(0,'두 지역의 직접 단속비와 공동비(없으면 0원/일)를 지역별 발생 기준으로 알려주세요.')
    if fields.get('intent') in ('dedup','observation'):
        prompts=[] if observed else ['검지기 교통량을 확인하려면 날짜와 지점 번호를 알려주세요. 예: 2025년 1월 22일 D-24, D-26.']
    prompt='\n\n'.join(prompts) or None
    if prompt:
        answers.append(prompt)
    return reply('\n\n'.join(answers) or result['summary'],prompt)
