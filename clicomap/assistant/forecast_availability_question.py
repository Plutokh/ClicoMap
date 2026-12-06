"""Handle questions about a forecast's publication clock before policy guidance."""

from copy import deepcopy
import re

from clicomap.planning.forecast_availability import TIME_LABELS
from clicomap.reporting.forecast_availability import KIND,build

from .conversation_state import archive_result
from .forecast_availability_intake import NEW, extract, follows, purpose, starts
from .provider import ProviderError
from .region_intake import _PROVINCES, _parts, is_region_reply, resolve
from .source_selection import select


def try_respond(previous,text,regions,*,config=None):
    previous=previous or {}
    active=previous.get('route')==KIND and not NEW.search(text)
    opening=starts(text)
    if not (active or opening):
        return None
    discussed=(previous.get('result') or {}).get('document',{})
    code,issue=resolve(text,regions)
    region_only=code is not None and is_region_reply(text,code,regions)
    awaiting_area=issue and not previous.get('fields',{}).get('region')
    if active and not (opening or follows(text) or region_only or awaiting_area):
        return None
    if active and not opening and not purpose(text) and re.search(r'예산|가동\s*조정|건강\s*편익|농도를\s*예측|전망\s*범위',text):
        return None

    from .conversation import new_state

    old=deepcopy(previous or new_state())
    archive_result(old)
    base=deepcopy(old['fields']) if active else {}
    if not active and previous.get('route')=='forecast':
        prior_region=discussed.get('region') or previous.get('forecast_context',{}).get('region')
        source=next((row for row in regions if row['code']==prior_region),None)
        if source:
            base['region']=dict(code=source['code'],name=source['name'])
        if discussed.get('target_date'):
            base['target_date']=discussed['target_date']
    state=new_state()
    state.update(route=KIND,fields=deepcopy(base),revision=old['revision']+1,history=old['history'],
                 question=((old['question']+'\n' if active and base else '')+text)[-4000:],
                 messages=[*old['messages'][-38:],dict(role='user',content=text)])

    def reply(content,prompt=None):
        if prompt:
            state['clarification']=dict(prompt=prompt,choices=[],reason='보관 전망의 날짜와 실제 발표·입수 시각을 따로 확인합니다.')
        state['messages'].append(dict(role='assistant',content=content))
        return state

    if issue:
        return reply(str(issue),str(issue))
    try:
        items=extract(text)
        geographic=None
        if code:
            source=next(row for row in regions if row['code']==code)
            geographic=dict(code=code,name=source['name'])
            quote=_region_quote(text,source['name'],region_only)
            if not quote:
                prompt='예보 지역을 시도와 시군구 이름으로 알려주세요.'
                return reply(prompt,prompt)
            items['region']=dict(key='region',value=source['name'],quote=quote,label='예보 대상 지역')
        if not items and (intent:=purpose(text)):
            items['intent']=dict(key='intent',value='availability',quote=intent[0],label='자료 시각 확인')
        if not items:
            prompt='예보 대상일이나 확인할 발표·입수 시각을 날짜와 함께 알려주세요.'
            return reply(prompt,prompt)
        if geographic and base.get('region') and geographic!=base['region']:
            base.pop('times',None);base.pop('observation_date',None)
        fields=deepcopy(base)
        if (requested:=items.get('target_date')) and base.get('target_date') and requested['value']!=base['target_date']:
            fields.pop('times',None);fields.pop('observation_date',None)
        if geographic:
            fields['region']=geographic
        for key,item in items.items():
            if key in ('target_date','observation_date'):
                fields[key]=item['value']
            elif key in TIME_LABELS:
                fields.setdefault('times',{})[key]={**item['value'],'quote':item['quote']}
        approved=select(text,list(items.values()),'예보 발표·잠정 관측·확정 관측 입수 시각, 집계일과 대상일을 구분해 원문에서 확인하세요.',config) if config is not None else []
        result=build(fields,state['question'])
    except ProviderError as error:
        state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return reply('AI가 이번 날짜나 시각을 확인하지 못했습니다. 앞선 비교는 기록에 보관했습니다.','적용할 날짜나 시각을 다시 알려주세요.')
    except ValueError as error:
        return reply(str(error),str(error))

    state['fields']=fields
    if approved:
        values={row['key']:row['value'] for row in approved}
        state['interpreter']='compatible_llm'
        state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                                 proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                 reason='시각의 역할과 날짜를 원문에서 확인') for row in approved])
    work=result['document']['work']
    if work['comparisons'] or fields.get('region') and fields.get('target_date'):
        state['result']=result
    note=result['summary']
    prompt=None
    times=fields.get('times',{})
    if times and not work['comparisons']:
        prompt=('이 예보의 실제 발표 시각을 날짜와 함께 알려주세요.' if not times.get('issued_at') else
                '같은 관측 자료의 잠정 또는 확정 입수 시각을 날짜와 함께 알려주세요.')
    elif not (fields.get('region') and fields.get('target_date')) and not work['comparisons']:
        prompt='보관 전망과 입력 날짜를 확인할 시군구와 대상일을 알려주세요.' if not fields.get('region') else '보관 전망과 입력 날짜를 확인할 예보 대상일을 알려주세요.'
    elif result['document']['archive']['state']=='no_matching_row' and not work['comparisons']:
        bounds=result['document']['archive']
        note=('이 지역에는 요청한 대상일의 보관 전망이 없습니다.'+ (f" 보유 날짜는 {bounds['first']}~{bounds['last']}입니다." if bounds['first'] else '')+' '+note)
    if prompt:
        note+=' '+prompt
    return reply(note,prompt)


def _region_quote(text,name,region_only):
    if region_only:
        return text
    if name in text:
        return name
    parts=_parts(name)
    province=next((pattern for _,pattern in _PROVINCES if re.fullmatch(pattern,parts[0])),re.escape(parts[0]))
    district=r'\s*'.join(re.escape(part) for part in parts[1:])
    if match:=re.search(rf'(?<![가-힣])(?:{province})\s*{district}',text):
        return match[0]
    return parts[-1] if parts[-1] in text else None
