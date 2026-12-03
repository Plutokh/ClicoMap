"""Confirm school exposure inputs against the current turn before applying them."""

from copy import deepcopy
import re

from clicomap.planning.school_exposure import (
    INTERVALS, KIND, PHYSICS, SCALARS, SERIES, assess, checked,
)
from clicomap.reporting.school_exposure import build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


TRAFFIC = re.compile(r'(?:학교|스쿨존|교문|통학로).{0,12}(?:차량|자동차|교통|공회전|도로)|통학\s*차량.{0,8}(?:저감|배출|제한)')
CLASS = re.compile(r'(?:교실|학교).{0,12}(?:환기|창문|급기)')
PM = r'(?:PM\s*2\.5|초미세먼지)'
PM_UNIT = r'(?:µg|μg|ug|㎍)\s*/\s*(?:m³|m3|㎥)'
NUM = r'[+−-]?(?:\d+)(?:\.\d+)?'
SEP = r'\s*(?:(?:은|는|이|가|을|를|의|:|=)\s*)?'
UNITS = {'시간':'시간|분|h','m³':'m³|m3|㎥','µg/m³':PM_UNIT,'회/h':r'회\s*/\s*(?:h|시간)|ACH|h⁻¹',
         '%':'%|퍼센트','µg/h':r'(?:µg|μg|ug|㎍)\s*/\s*(?:시간|h)',
         'm³/h':r'(?:m³|m3|㎥)\s*/\s*(?:시간|h|min|분)','분':'분|시간'}
FORMS = {
    'step':r'(?:관측\s*|평균\s*)?구간\s*(?:길이|간격)',
    'volume':r'교실\s*(?:체적|부피)',
    'initial':rf'(?:초기|시작)\s*교실\s*{PM}',
    'baseline_air':r'(?:기존|닫은\s*상태)\s*외기\s*교환율',
    'open_air':r'(?:개방|연\s*상태)\s*외기\s*교환율',
    'baseline_pen':r'(?:기존|닫은\s*상태)\s*(?:외기\s*)?입자\s*통과율',
    'open_pen':r'(?:개방|연\s*상태)\s*(?:외기\s*)?입자\s*통과율',
    'source':rf'교실\s*(?:내부|내)\s*(?:{PM}\s*)?발생률',
    'deposition':r'교실\s*(?:입자\s*)?침착률',
    'cadr':r'공통\s*(?:유효\s*)?CADR',
    'breath':r'(?:학생|아동)\s*호흡률',
    'threshold':rf'(?:창문\s*)?개방\s*기준\s*(?:{PM})?',
    'clock_shift':r'교실\s*(?:센서|측정기)\s*시각\s*보정',
}
LIST_FORMS = {
    'base_out':rf'(?:기준|미시행)\s*(?:외기|실외)\s*{PM}',
    'policy_out':rf'(?:차량\s*저감\s*후|차량\s*정책\s*후|시행)\s*(?:외기|실외)\s*{PM}',
    'trigger':rf'(?:판정용|개방\s*판정용)\s*(?:외기|실외)\s*{PM}',
    'obs_out':rf'(?:외기|실외)\s*(?:측정소\s*)?관측\s*{PM}',
    'obs_in':rf'(?:교실|실내)\s*(?:측정기\s*)?관측\s*{PM}',
}
REPLAY = '확인한 학교 노출 조건으로 다시 계산'


def _value(key, raw, unit):
    value=number_value(raw.replace('−','-'))
    target=SCALARS[key][1]
    if target=='시간' and unit=='분':
        value/=60
    if target=='분' and unit=='시간':
        value*=60
    if target=='m³/h' and re.search(r'(?:min|분)$',unit,re.I):
        value*=60
    return checked(key,value)


def _records(text, old, pending, opening, place, code):
    records={}
    def add(key,value,quote,label):
        if key in records and records[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값 하나를 확인해 주세요.')
        records[key]=dict(key=key,value=value,quote=quote.strip(),label=label)

    if place:
        name=place.split()[-1]
        add('place',place,name if name in text else text,'대상 지역')
        add('region',code,name if name in text else text,'지역 식별')
    if match:=re.search(r'(?:방학|비재실).{0,16}(?:노출|흡입).{0,15}(?:빼|제외|제거)',text):
        add('exclude_vacation',True,match[0],'방학을 학생 노출에서 제외')
    if match:=re.search(r'(?:실외|외기)\s*농도.{0,9}낮은\s*(?:날|때|시간대)에만\s*(?:창문|환기)|창문.{0,9}(?:기준\s*(?:미만|이하)|낮을\s*때만)',text):
        add('rule',True,match[0],'외기 농도가 낮은 구간만 개방')
    if match:=re.search(r'(?:창문|개선안).{0,8}(?:항상|전\s*구간)\s*(?:개방|열)|개방\s*규칙\s*(?:빼|해제|제외)',text):
        add('rule',False,match[0],'개선안의 모든 구간에서 개방')
    if match:=re.search(r'(?:측정소|센서|측정기|관측).{0,40}(?:시각|시간|시차).{0,22}(?:어긋|맞추|보정|느리|늦|빠르|비교)|(?:시간|시각)\s*정렬',text):
        add('mode','timing',match[0],'관측 시각 정렬')
    elif match:=re.search(r'(?:배출|실외|외기).{0,44}교실.{0,20}(?:노출|흡입).{0,18}(?:과정|단계|경로)|(?:연결|대입)\s*(?:과정|식)',text):
        add('mode','trace',match[0],'외기·교실·흡입량 계산 단계')
    elif match:=re.search(r'대안\s*비교(?:로)?\s*(?:다시|돌아)|어느\s*(?:사업|대안).{0,25}(?:줄|낫|비교)',text):
        add('mode','compare',match[0],'단독·공동 대안 비교')
    elif 'rule' in records:
        add('mode','compare',records['rule']['quote'],'창문 개방 규칙을 반영한 대안 비교')
    if match:=re.search(r'서울\s*(?:두|2)\s*(?:초등)?학교\s*공개\s*관측',text):
        add('public_case',True,match[0],'서울 학교 공개 관측 예시')
    if match:=re.search(r'(?:만\s*)?(\d{1,2})\s*세\s*(안정|걷기|느린\s*달리기)(?:\s*시|\s*때)?\s*(?:국내|한국)\s*(?:\w+\s*)?참고',text):
        activity='느린 달리기' if match[2].startswith('느린') else match[2]
        add('breath_reference',dict(age=int(match[1]),activity=activity),match[0],'나이·활동별 국내 호흡률 참고')
    for key,pattern in FORMS.items():
        unit=UNITS[SCALARS[key][1]]
        for match in re.finditer(rf'{pattern}{SEP}({NUM})\s*({unit})(?![\dA-Za-z/])',text,re.I):
            tail=text[match.end():]
            after=re.match(rf'\s*에서\s*({NUM})\s*({unit})(?:으)?로',tail,re.I)
            boundary=re.match(r'\s*(이하|미만)',tail)
            if not after and re.match(r'\s*(?:~|또는|이상|초과|이하|미만)',tail) and not (key=='threshold' and boundary):
                raise ValueError(SCALARS[key][0]+'에 적용할 값 하나를 알려주세요.')
            quote=match[0]+(after[0] if after else boundary[0] if key=='threshold' and boundary else '')
            add(key,_value(key,*(after.groups() if after else match.groups())),quote,SCALARS[key][0])
            if key=='threshold':
                add('rule',True,quote,'외기 농도를 기준으로 개방')
                if boundary:
                    add('inclusive',boundary[1]=='이하',quote,'기준과 같은 농도의 창문 개방 여부')
    if match:=re.search(rf'교실\s*(?:센서|측정기)(?:가|는)?\s*({NUM})\s*(분|시간)\s*(늦|느리|빨라|빠르|앞서)',text):
        shift=_value('clock_shift',match[1],match[2])
        add('clock_shift',shift if match[3] in ('늦','느리') else -shift,match[0],SCALARS['clock_shift'][0])
    sequence=rf'{NUM}(?:\s*[,/，]\s*{NUM}){{0,95}}'
    for key,pattern in LIST_FORMS.items():
        for match in re.finditer(rf'{pattern}{SEP}({sequence})\s*{PM_UNIT}',text,re.I):
            values=[number_value(v.strip().replace('−','-')) for v in re.split(r'[,/，]',match[1])]
            add(key,values,match[0],SERIES[key])
    for key,label in INTERVALS.items():
        pattern=label.replace(' ',r'\s*')
        if match:=re.search(rf'{pattern}(?:\s*번호)?{SEP}(\d+(?:\s*[,/，]\s*\d+){{0,95}})(?!\d)',text):
            add(key,[int(v) for v in re.split(r'[,/，]',match[1])],match[0],label)
    if not records and pending in FORMS:
        unit=UNITS[SCALARS[pending][1]]
        if match:=re.fullmatch(rf'({NUM})\s*({unit})(?:요|이요|입니다)?[.!]?',text,re.I):
            add(pending,_value(pending,match[1],match[2]),match[0],SCALARS[pending][0])
            if pending=='threshold':
                add('rule',True,match[0],'외기 농도를 기준으로 개방')
    if not records and pending in LIST_FORMS:
        if match:=re.fullmatch(rf'({sequence})\s*{PM_UNIT}(?:요|입니다)?[.!]?',text,re.I):
            add(pending,[number_value(v.strip().replace('−','-')) for v in re.split(r'[,/，]',match[1])],match[0],SERIES[pending])
    if 'mode' not in records and opening and not old.get('mode'):
        add('mode','compare',TRAFFIC.search(text)[0],'학교 앞 차량과 교실 환기의 대안 비교')
    return list(records.values())


def _next(fields,work):
    if 'place' not in fields:
        return 'place','어느 지역의 학교를 검토할까요?'
    mode=fields.get('mode','compare')
    if mode=='timing':
        prompts={
            'step':'날짜·시간대를 같게 한 뒤 관측 평균 구간 길이를 알려주세요. 예를 들어 1시간입니다.',
            'clock_shift':'교실 센서의 시계가 몇 분 느렸거나 빨랐나요? 차이가 없으면 ‘교실 센서 시각 보정 0분’으로 입력하세요.',
            'obs_out':'같은 시작 시각부터 외기 관측 PM2.5를 구간 순서대로 알려주세요.',
            'obs_in':'같은 기준 시각부터 기록된 교실 관측 PM2.5를 구간 순서대로 알려주세요.',
        }
        key=next((k for k in prompts if k not in fields),None)
        return key,prompts.get(key)
    if fields.get('exclude_vacation') and not fields.keys() & INTERVALS.keys():
        return 'vacation','방학 구간 또는 실제 재실 구간의 번호를 알려주세요. 예를 들어 ‘방학 구간 2, 3’입니다.'
    if fields.get('rule') and 'threshold' not in fields:
        return 'threshold','어느 PM2.5 농도에서 창문을 열까요? 예를 들어 ‘개방 기준 PM2.5 25µg/m³ 이하’입니다.'
    for key in ('base_out','policy_out','trigger'):
        if key in fields or key=='trigger' and not fields.get('rule'):
            continue
        if key=='trigger':
            return key,'창문을 열기 전에 알 수 있는 판정용 외기 PM2.5를 같은 구간 순서로 알려주세요.'
        phrase='기준 외기 PM2.5' if key=='base_out' else '차량 저감 후 외기 PM2.5'
        return key,f'학교 앞의 {phrase}를 같은 시간 구간 순서로 알려주세요. 배출량(kg)만 있으면 교실 농도로 환산할 수 없습니다.'
    if key:=next((k for k in PHYSICS if k not in fields),None):
        name,unit,*_=SCALARS[key]
        return key,f'{name}({unit}) 값을 알려주세요.'
    if work['breath'] is None and work['paths'].get('baseline',{}).get('hours'):
        return 'breath','학생 호흡률(m³/h)을 알려주세요. 국내 참고를 쓰려면 ‘만 9세 안정 국내 참고’처럼 나이와 활동을 입력하세요.'
    return None,None


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old=previous or new_state()
    opening=bool(TRAFFIC.search(text) and CLASS.search(text))
    active=old.get('route')==KIND and not re.search(r'새\s*(?:대화|질문)|처음부터|다른\s*정책',text)
    if not (opening or active):
        return None
    prior=deepcopy(old['fields']) if active else {}
    code,issue=resolve(text,regions)
    place=next((r['name'] for r in regions if r['code']==code),None)
    if active and place and not (opening or is_region_reply(text,code,regions) or '지역' in text):
        place=None
    state=deepcopy(old)
    try:
        rows=_records(text,prior,(old.get('clarification') or {}).get('field'),opening,place,code)
        if not rows and not (active and text.splitlines()[0]==REPLAY):
            return None
        if issue and not (place or prior.get('place')):
            raise ValueError(str(issue))
        changes={r['key']:r['value'] for r in rows}
        if 'region' in changes and prior.get('region') and changes['region']!=prior['region']:
            prior={'mode':prior.get('mode','compare')}
        if 'breath_reference' in changes and 'breath' not in changes:
            prior.pop('breath',None)
        if 'breath' in changes:
            prior.pop('breath_reference',None)
        fields=prior|changes
        selected=select(text,rows,'학교 앞 외기·교실 관측, 학생 재실과 운영 대안에 명시된 조건만 확인하세요.',config) if config and rows else []
        work=assess(fields)
        key,prompt=_next(fields,work)
        question=(((old.get('question') or '')+'\n추가 조건: ' if active else '')+text)[-4000:]
        result=build(fields,question,prompt)
    except (ValueError,ProviderError) as exc:
        mode='llm_rejected' if isinstance(exc,ProviderError) else 'local'
        prompt='AI가 이번 조건을 확인하지 못했습니다. 바꿀 값과 단위를 알려주세요.' if mode=='llm_rejected' else str(exc)
        extraction=dict(message=text,interpreter=mode,read_only=True,applied_fields={})
        if isinstance(exc,ProviderError):
            extraction['failure_code']=exc.code
        state.update(route=KIND,fields=old['fields'] if active else {},revision=old['revision']+1,view_request='대화',
                     interpreter=mode,extraction=extraction,result_revision=result_revision(old) if old.get('result') else None,
                     clarification=dict(prompt=prompt,choices=[],reason='학교 노출 조건 확인'),
                     messages=[*old['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=prompt)])
        return state
    archive_result(state)
    for obsolete in ('view_request','pending_recheck'):
        state.pop(obsolete,None)
    mode='compatible_llm' if selected else 'local'
    extraction=dict(message=text,interpreter=mode,applied_fields=changes)
    if selected:
        extraction.update(ai_updates=changes,proposals=[dict(key=r['label'],value=r['value'],quote=r['quote'],
                          status='accepted',reason='원문과 단위를 확인했습니다.') for r in selected])
    else:
        extraction['local_updates']=changes
    state.update(route=KIND,fields=fields,question=question,result=result,revision=old['revision']+1,interpreter=mode,
                 extraction=extraction,clarification=dict(prompt=prompt,field=key,choices=[],reason='계산에 필요한 조건') if prompt else None,
                 messages=[*old['messages'][-38:],dict(role='user',content=text),
                           dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'],prompt))))])
    return state
