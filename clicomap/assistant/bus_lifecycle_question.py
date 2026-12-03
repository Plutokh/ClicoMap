"""Link rural-bus questions to checked parameters and preserve follow-up conditions."""

from copy import deepcopy
import re

from clicomap.planning.bus_lifecycle import (
    ADVANCE_ALL, ADVANCE_EARLY, CAPSS_CHOICE, CAPSS_ROWS, ELECTRIC, GRANT_TERMS, OPERATE_TO_END, SPECS, next_input,
)
from clicomap.reporting.bus_lifecycle import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET
from .sweeping_trial_question import SCALAR, _values


BUS = re.compile(r'(?:농촌|마을|읍면)\s*(?:마을\s*)?버스')
RETROFIT = re.compile(r'매연\s*저감|배출\s*저감\s*장치|\bDPF\b|장치\s*부착',re.I)
VIEWS = {
    'evidence':r'설치\s*증빙|(?:실도로|실제\s*도로)\s*배출.{0,12}검증',
    'cross':r'(?:누적|감축).{0,24}(?:교차|역전)|(?:교차|역전)\s*시점',
    'retirement':r'당겨|앞당|미상각|조기\s*폐차.{0,18}(?:비용|회수)|보조금\s*회수',
    'compare':r'정비비.{0,12}비교|(?:전체|감축량)\s*(?:다시\s*)?비교',
}
EXIT = re.compile(r'통학\s*버스|항만\s*화물차|보일러|다른\s*정책|도로\s*청소')
COUNT = r'(?P<count>\d{1,6}|한|두|세|네|하나|둘|셋|넷)\s*대'
SMALL = {'한':1,'두':2,'세':3,'네':4,'하나':1,'둘':2,'셋':3,'넷':4}
TIME = r'(?P<time>\d{1,3})\s*(?P<unit>개월|년)'
NATURAL_TIME = {
    'horizon':rf'(?:향후|앞으로|(?:공통\s*)?평가\s*기간(?:은|을)?|(?:평가\s*)?기간을)\s*{TIME}',
    'advance':rf'(?:폐차(?:\s*예정일|\s*시기)?(?:이|을|를)?\s*)?{TIME}\s*(?:일찍|당겨|앞당)',
}
UNITS = {'대':r'대','개월':r'개월','kg/대·년':r'kg(?:\s*/\s*대[·ㆍ]년)?','km/대·년':r'km(?:\s*/\s*대[·ㆍ]년)?',
         'g/km':r'g\s*/\s*km','km/h':r'km\s*/\s*h','%':r'%|퍼센트','원':r'원','원/대·년':r'원(?:\s*/\s*대[·ㆍ]년)?'}
READY = (
    (OPERATE_TO_END,'operate_to_end',True,'나머지 차량의 운행 종료'),
    (ADVANCE_ALL,'advance_scope','all','폐차 변경 범위'),
    (ADVANCE_EARLY,'advance_scope','early','폐차 변경 범위'),
    (GRANT_TERMS,'grant_terms',True,'순천시 장치 보조금 회수율'),
    (ELECTRIC,'electric',True,'교체 후 전기버스의 배기관 배출 범위'),
    *((CAPSS_CHOICE.format(row[0]),'capss_class',key,'기존 차량군의 차종과 실적용연식') for key,row in CAPSS_ROWS.items()),
)


def _extract(text,pending,place,place_quote,opening):
    proposals = {}

    def put(key,value,quote,label):
        if key in proposals and proposals[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        proposals[key] = dict(key=key,value=value,quote=quote,label=label)

    def months(match):
        return int(match['time'])*(12 if match['unit']=='년' else 1)

    def count(match):
        token = match['count']
        return SMALL[token] if token in SMALL else int(token)

    if place:
        put('place',place['name'],place_quote,'대상 지역')
    for view,pattern in VIEWS.items():
        if match:=re.search(pattern,text,re.I):
            put('view',view,match[0],'검토 목적')
            break
    if 'view' not in proposals and opening:
        put('view','compare',opening[0],'차량 대안 비교')
    for phrase,key,value,label in READY:
        if phrase in text.splitlines():
            put(key,value,phrase,label)
    for key,pattern in [('replace_count',rf'교체(?:안)?\s*{COUNT}'),('dpf_count',rf'(?:장치(?:안|\s*부착)?|DPF)\s*{COUNT}')]:
        for match in re.finditer(pattern,text,re.I):
            if not re.match(NEG,text[match.end():]):
                put(key,count(match),match[0],SPECS[key][0])
    if match:=re.search(rf'(?:차령이\s*(?:높은|많은)|노후(?:된)?|먼저\s*폐차할)\s*{COUNT}(?:는|가|를)?\s*{TIME}\s*(?:만\s*)?(?:더\s*)?(?:운영|운행)',text):
        put('early_count',count(match),match[0],SPECS['early_count'][0])
        put('early_months',months(match),match[0],SPECS['early_months'][0])
    for key,pattern in NATURAL_TIME.items():
        for match in re.finditer(pattern,text):
            if not re.match(NEG,text[match.end():]):
                put(key,months(match),match[0],SPECS[key][0])
    if 'advance_scope' not in proposals and (match:=re.search(r'장치(?:\s*부착)?\s*차량\s*전체|먼저\s*폐차할\s*(?:장치\s*)?차량만',text)):
        if pending==('advance_scope',) or 'advance' in proposals:
            put('advance_scope','all' if '전체' in match[0] else 'early',match[0],'폐차 변경 범위')
    for key,(label,unit,_) in SPECS.items():
        pattern = re.escape(label).replace(r'\ ',r'\s*')
        if key.endswith('_rate'):
            pattern += r'(?:량)?'
        if key=='speed':
            pattern += r'|평균\s*(?:차속|속도)'
        if unit=='개월':
            for match in re.finditer(rf'(?:{pattern})\s*(?:은|는|을|를|[:：])?\s*{TIME}',text):
                if not re.match(NEG,text[match.end():]):
                    put(key,months(match),match[0],label)
            if pending==(key,) and (match:=re.fullmatch(TIME+r'[ .!?]*(?:만\s*)?(?:운영|운행|이요|예요|입니다|요)?[ .!?]*',text)):
                put(key,months(match),match[0],label)
            continue
        for value,quote in _values(text,pattern,UNITS[unit],MONEY_NUM if unit.startswith('원') else SCALAR,bare=pending==(key,)):
            if unit in ('대','원','원/대·년') and value.is_integer():
                value = int(value)
            put(key,value,quote,label)
    return proposals


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = BUS.search(text) if RETROFIT.search(text) else None
    if not (active or opening) or EXIT.search(text):
        return None
    place,place_quote,issue = _place(text,regions)
    location = re.sub(r'\s*변경(?:해\s*(?:줘요?|주세요)|합니다)?[.!?]?\s*$', '', text)
    region_reply = bool(place and is_region_reply(location,place.get('code','whole'),regions if 'code' in place else [dict(code='whole',name=place['name'])]))
    if not (opening or region_reply or re.search(r'(?:대상\s*)?지역\s*(?:은|을|:)',text)):
        place,place_quote,issue = None,None,None
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    before = deepcopy(old['fields']) if active else {'view':'compare'}

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=before,question=question,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt='',choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='두 안의 운행 범위와 비용 근거를 맞춥니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if old.get('result') and active:
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue:
            return hold(str(issue))
        proposals = _extract(text,pending,place,place_quote,opening)
        if not proposals:
            return None
        updates = {key:row['value'] for key,row in proposals.items()}
        fields = deepcopy(before)
        if place and fields.get('place') not in (None,place['name']):
            fields = {'view':fields['view']}
        if 'electric' in updates:
            fields.pop('new_replace',None)
        fields.update(updates)
        accepted = select(text,list(proposals.values()),
            '마을버스 교체 대수와 장치 부착 대수를 구분합니다. 공통 평가기간, 각 차량군의 운행 기간과 폐차를 당기는 기간은 별개입니다. 비용과 연간 대당 배출값은 원문에 있을 때만 확인합니다.',
            config) if config is not None else []
        calculated = build(fields,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 확인하지 못했습니다. 바꿀 조건과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=fields,result=calculated)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 조건과 단위 확인') for row in accepted])
    return finish(calculated['summary'],*next_input(fields,calculated['document']['work']))
