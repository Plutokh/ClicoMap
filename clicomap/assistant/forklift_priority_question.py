"""Edit only the forklift conditions supported by the user's current words."""

from copy import deepcopy
import re

from clicomap.planning.forklift_priority import (
    FUEL_SCOPE, LOAD_CHOICE, PUBLIC_CHOICE, SPECS, SPECIES, TIER_CHOICES, UNCHANGED, UNIFORM, WELL_MIXED, next_input,
)
from clicomap.reporting.forklift_priority import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, number_value
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET
from .sweeping_trial_question import SCALAR, _values


FORKLIFT = re.compile(r'지게차')
SITE = re.compile(r'공장|창고|작업장|실내.{0,30}야외|야외.{0,30}실내')
EXIT = re.compile(r'항만|부두|야드트랙터|다른\s*정책|굴착기')
VIEWS = {
    'boundaries':r'(?:작업장|근로자|실내)\s*노출|도시\s*(?:직접\s*)?배출(?:량)?(?:을|이|과)?\s*(?:각각|어디|계산)',
    'hours':r'가동.{0,32}(?:늘어난|감축이|감축량이|달라)|가동시간.{0,25}(?:바뀌|재계산)',
    'power':r'(?:엔진|정격)\s*출력.{0,28}(?:부하|무엇을|어느|어떤)|실측.{0,22}(?:정격|부하).{0,12}비교',
    'portfolio':r'실내.{0,42}(?:야외|우선)|같은\s*예산|우선순위',
}
UNITS = {'대':'대','원':'원','L/년':r'(?:L|리터)(?:\s*/\s*년)?','%':r'%|퍼센트','시간':'시간','일':'일',
         'kW':'kW','g/L':r'g\s*/\s*(?:L|리터)','g/kWh축':r'g\s*/\s*kWh(?:축)?','g/h':r'g\s*/\s*(?:h|시간)',
         'm³':r'm[³3]|㎥','회/h':r'회\s*/\s*(?:h|시간)','kg/년':r'kg\s*/\s*년'}
ALIASES = {
    'fleet':r'(?:전체|총)\s*(?:경유\s*)?지게차(?:\s*대수)?|(?<!실내 )(?<!야외 )경유\s*지게차',
    'indoor':r'실내(?:\s*지게차)?(?:\s*대수)?','outdoor':r'야외(?:\s*지게차)?(?:\s*대수)?',
    'budget':r'(?:공통|총)\s*(?:개조\s*)?예산', 'fuel':r'부서\s*(?:연간\s*)?(?:경유|연료)\s*(?:사용량|총량)',
    'rated':r'(?:기존\s*)?(?:엔진\s*)?(?:대당\s*)?정격\s*출력','load':r'(?:평균\s*)?엔진\s*부하율',
    'average':r'(?:실측|실제)\s*(?:평균\s*)?(?:엔진\s*)?축\s*출력',
    'before_h':r'(?:변경\s*전|기존)\s*(?:대당\s*)?하루\s*가동(?:시간)?',
    'after_h':r'(?:변경\s*후|이후)\s*(?:대당\s*)?하루\s*가동(?:시간)?',
    'affected':r'(?:변경|교체|전환)\s*대상\s*대수',
}
HOURS = re.compile(rf'(?P<before>{SCALAR})\s*시간\s*(?:에서|→)\s*(?P<after>{SCALAR})\s*시간')
CHOICES = (
    (PUBLIC_CHOICE,'public_cost','공표 개조 단가'),(FUEL_SCOPE,'fuel_only','부서 총량의 지게차 전용 여부'),
    (UNIFORM,'uniform','같은 구역 대당 연료 균등'),(UNCHANGED,'same_duty','같은 장비·부하·가동일'),
    (WELL_MIXED,'same_room','정상상태 및 환기 고정'),
    (LOAD_CHOICE,'capss_load','CAPSS 대표 엔진 부하율'),
)


def _extract(text,pending,place,place_quote,opening,prior):
    items = {}

    def put(key,value,quote,label):
        if key in items and items[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=label)

    if place:
        put('place',place['name'],place_quote,'대상 지역')
    if opening or re.search(r'비교|평가|보여|어떻게|무엇',text):
        for view,pattern in VIEWS.items():
            if match:=re.search(pattern,text):
                put('view',view,match[0],'검토 목적')
                break
    if 'view' not in items and opening and not prior:
        put('view','portfolio',opening[0],'실내·야외 우선순위 비교')
    for phrase,key,label in CHOICES:
        if phrase in text.splitlines():
            put(key,True,phrase,label)
    for tier,phrase in TIER_CHOICES.items():
        if phrase in text.splitlines():
            put('tier',tier,phrase,'확인한 CAPSS 엔진 규제 단계')
            put('species','NOx',phrase,'대상 물질')
    if match:=re.search(r'(?:부서|공장)\s*(?:연료\s*)?(?:총량|합계)(?:만|뿐)',text):
        put('pooled_fuel',True,match[0],'장비별 급유 원장 없음')
    if (items.get('view',{}).get('value')=='hours' or prior.get('view')=='hours') and (match:=HOURS.search(text)):
        if not re.match(NEG,text[match.end():]):
            for key,group in (('before_h','before'),('after_h','after')):
                put(key,number_value(match[group]),match[0],SPECS[key][0])
    for key,(label,unit,_) in SPECS.items():
        main = re.escape(label).replace(r'\ ',r'\s*')
        pattern = '|'.join((main,ALIASES[key])) if key in ALIASES else main
        wording = text.replace(LOAD_CHOICE,'') if key=='load' and 'capss_load' in items else text
        for value,quote in _values(wording,pattern,UNITS[unit],MONEY_NUM if unit=='원' else SCALAR,bare=pending==(key,)):
            put(key,int(value) if unit in ('대','원','일') and value.is_integer() else value,quote,label)
    names = '|'.join(map(re.escape,SPECIES))
    for match in re.finditer(rf'(?:대상\s*물질|배출\s*물질|물질)(?:은|을|:)?\s*(?P<s>{names})|\b(?P<p>{names})\s*(?:배출계수|직접\s*배출)',text,re.I):
        if not re.match(NEG,text[match.end():]):
            put('species',next(s for s in SPECIES if s.casefold()==(match['s'] or match['p']).casefold()),match[0],'대상 물질')
    return items


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = FORKLIFT.search(text) if SITE.search(text) else None
    if not (active or opening) or EXIT.search(text):
        return None
    place,quote,issue = _place(text,regions)
    location = re.sub(r'\s*변경(?:해\s*(?:줘요?|주세요)|합니다)?[.!?]?\s*$', '', text)
    region_only = bool(place and is_region_reply(location,place.get('code','whole'),regions if 'code' in place else [dict(code='whole',name=place['name'])]))
    if not (opening or region_only or re.search(r'(?:대상\s*)?지역\s*(?:은|을|:)',text)):
        place,quote,issue = None,None,None
    prior = deepcopy(old['fields']) if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=prior,question=question,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary,keys=(),prompt='',choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='비교할 장비·연료 원장과 계산 범위를 맞춥니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if old.get('result') and active:
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue:
            return hold(str(issue))
        proposed = _extract(text,pending,place,quote,opening,prior)
        if not proposed:
            return None
        updates = {key:row['value'] for key,row in proposed.items()}
        fields = deepcopy(prior) or {'view':'portfolio'}
        if place and fields.get('place') not in (None,place['name']):
            fields = {'view':fields['view']}
        if 'species' in updates and fields.get('species') not in (None,updates['species']):
            for key in ('fuel_factor','shaft_factor','room_rate','indoor_mass','outdoor_mass'):
                fields.pop(key,None)
        if 'public_cost' in updates:
            fields.pop('indoor_cost',None)
            fields.pop('outdoor_cost',None)
        if 'tier' in updates:
            fields.pop('shaft_factor',None)
        if 'capss_load' in updates:
            if 'load' in updates:
                raise ValueError('직접 입력한 부하율과 CAPSS 48% 중 어느 값을 적용할까요?')
            fields.pop('load',None)
        if 'load' in updates:
            fields.pop('capss_load',None)
        fields.update(updates)
        accepted = select(text,list(proposed.values()),
            '실내와 야외의 대수, 부서 연료 총량과 대상 전용 확인, 정격과 실측 평균 축출력을 구분하세요. 앞뒤 가동시간과 실내·도시 배출 경계에 적힌 입력을 확인하세요.',config) if config is not None else []
        result = build(fields,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 확인하지 못했습니다. 바꿀 값과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=fields,result=result)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 조건과 단위 확인') for row in accepted])
    return finish(result['summary'],*next_input(fields,result['document']['work']))
