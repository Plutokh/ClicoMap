"""Resolve current and follow-up assumptions for port truck conversion."""

from copy import deepcopy
import re

from clicomap.planning.freight_electrification import CAPSS_ROWS, GRID_CHOICE, PORT_CHOICES, ROAD_CHOICE, SPECS, next_input
from clicomap.reporting.freight_electrification import KIND, build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET
from .sweeping_trial_question import _values


TRUCK = re.compile(r'(?:화물\s*차|트럭|견인차)')
PORT = re.compile(r'항만|부두|컨테이너|[가-힣]{1,5}항(?=의|에서|\s|[,\.]|$)')
CONVERSION = re.compile(r'전기\s*(?:화물)?\s*(?:차|트럭)|전동화|무공해\s*(?:차|트럭)')
ROAD_SCOPE = re.compile(r'주행\s*거리|장거리|충전\s*대기|대당\s*운행|게이트|전환\s*대수')
EXIT = re.compile(r'보일러|도로\s*청소|선박\s*육상전력|다른\s*정책')
EVIDENCE_VIEW = re.compile(r'(?:등록|게이트|표본).{0,38}(?:표본|범위|맞출|대조|비교|대표성)')
LOGISTICS_VIEW = re.compile(r'충전\s*대기|운행\s*감소|배차|운송량|물류\s*(?:영향|차질)|미충족')
EMISSIONS_VIEW = re.compile(r'발전|전력\s*(?:계수|소비|배출)|간접\s*배출|kWh\s*/\s*km',re.I)
FULL = r'(?:전체(?:안|\s*전환안?)?|모두|전량|전부)'
PRIORITY = r'(?:장거리(?:\s*(?:군|우선(?:안|군|\s*전환안?)?))?|우선(?:\s*전환(?:안)?)?|상위(?:\s*차량)?)'
LABELS = {
    'full_count':(rf'{FULL}\s*(?:차량|화물차)?\s*(?:전환\s*)?(?:대수)?',r'대'),
    'priority_count':(rf'{PRIORITY}\s*(?:차량|화물차)?\s*(?:전환\s*)?(?:대수)?',r'대'),
    'days':(r'(?:한\s*대가\s*)?(?:연간\s*)?(?:실제(?:로)?\s*)?(?:운행(?:하는\s*날|일수?)|가동일수?)\s*(?:은|이|:)?\s*(?:연간?|연\s*)?',r'일'),
    'full_km':(rf'{FULL}\s*(?:차량)?(?:의)?\s*(?:대당\s*)?(?:하루\s*)?(?:일\s*)?(?:평균\s*)?주행\s*거리',r'km(?:/운행일|/일)?'),
    'priority_km':(rf'{PRIORITY}\s*(?:차량)?(?:의)?\s*(?:대당\s*)?(?:하루\s*)?(?:일\s*)?(?:평균\s*)?주행\s*거리',r'km(?:/운행일|/일)?'),
    'common_nox':(r'(?:두\s*(?:차량)?\s*군에\s*(?:적용할|공통으로)\s*|공통\s*)(?:경유\s*)?NOx\s*(?:배출\s*)?계수',r'g\s*/\s*km'),
    'full_nox':(rf'{FULL}\s*(?:차량군?)?(?:의)?\s*(?:거리\s*가중\s*)?(?:경유\s*)?NOx\s*(?:배출\s*)?계수',r'g\s*/\s*km'),
    'priority_nox':(rf'{PRIORITY}\s*(?:차량군?)?(?:의)?\s*(?:거리\s*가중\s*)?(?:경유\s*)?NOx\s*(?:배출\s*)?계수',r'g\s*/\s*km'),
    'electricity':(r'(?:충전기?\s*)?(?:입력\s*)?(?:주행\s*)?(?:전력\s*(?:소비량?|소비\s*원단위)|전비|전력량)',r'kWh\s*/\s*km'),
    'grid':(r'(?:충전\s*)?(?:소비단\s*(?:전력\s*)?|전력\s*(?:소비단\s*)?)NOx\s*(?:배출\s*)?계수',r'g\s*/\s*kWh'),
    'generation':(r'발전\s*(?:단\s*)?NOx\s*(?:배출\s*)?계수',r'g\s*/\s*kWh'),
    'delivery_loss':(r'송\s*배전\s*손실률',r'%|퍼센트'),
    'speed':(r'(?:두\s*군에\s*적용할\s*)?(?:운행\s*)?(?:평균\s*차속|평균\s*속도)',r'km\s*/\s*h'),
    'lost_trips':(r'충전으로\s*줄어드는\s*대당\s*하루\s*운행\s*횟수|(?:대당\s*)?(?:하루|일)\s*(?:운행\s*)?감소\s*(?:회차|횟수)',r'회(?:/대·운행일)?'),
    'initial_trips':(r'(?:충전\s*전|기존)\s*(?:대당\s*)?(?:하루\s*)?운행\s*(?:횟수|회차)',r'회(?:/대·운행일)?'),
    'restored_pct':(r'(?:다른\s*배차로\s*)?(?:보충하는\s*운행|대체\s*배차|운송\s*보충)\s*비중',r'%|퍼센트'),
    'trip_tonnes':(r'(?:미충족\s*운행\s*)?(?:1\s*회당|회당|대당)\s*(?:평균\s*)?(?:화물량|운송량|적재량)',r't(?:/회)?|톤'),
}
NUMBER = r'(?<![-.\d])([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)'
TAIL = r'\s*(?:이상|이하|미만|초과|[~∼～]|(?:에서|또는)\s*\d)'


def _extract(text, pending, place, quote, opening):
    proposals = {}

    def put(key, value, evidence, label):
        if key in proposals and proposals[key]['value']!=value:
            raise ValueError(label+'에 적용할 값을 하나로 알려주세요.')
        proposals[key] = dict(key=key,value=value,quote=evidence,label=label)

    if place:
        put('place',place['name'],quote,'대상 지역')
    if match:=EVIDENCE_VIEW.search(text):
        put('view','evidence',match[0],'자료 표본 검토')
    elif match:=LOGISTICS_VIEW.search(text):
        put('view','logistics',match[0],'충전 대기 물류 검토')
    elif match:=EMISSIONS_VIEW.search(text):
        put('view','emissions',match[0],'차량·발전 배출 분리')
    elif opening or (match:=re.search(r'감축\s*(?:전체|비교)|전체\s*비교|두\s*안\s*비교',text)):
        put('view','compare',opening[0] if opening else match[0],'전환안 감축 비교')
    if match:=re.search(r'(?:미충족|줄어드는|못\s*옮기는)\s*(?:실제\s*)?화물량|톤\s*(?:단위|으로|까지)',text):
        put('wants_tonnes',True,match[0],'미충족 운송량 검토')
    lines = text.splitlines()
    for plant in PORT_CHOICES:
        choice = GRID_CHOICE.format(plant=plant)
        if choice in lines:
            put('grid_plant',plant,choice,'선택한 공표 발전 원단위')
        elif (match:=re.search(r'2025년\s*'+plant+r'.{0,30}?(?:적용|써|사용)',text)) and not re.match(NEG,text[match.end():]):
            put('grid_plant',plant,match[0],'선택한 공표 발전 원단위')
    for key,row in CAPSS_ROWS.items():
        choice = ROAD_CHOICE.format(category=row[0])
        if choice in lines:
            put('road_reference',key,choice,'직접 NOx CAPSS 참고식 선택')
    for key,(pattern,unit) in LABELS.items():
        for value,evidence in _values(text,pattern,unit,bare=pending==(key,)):
            put(key,value,evidence,SPECS[key][0])
    if (match:=re.search(r'(?:연간?|1년에)\s*'+NUMBER+r'\s*일(?:간)?\s*(?:실제로\s*)?(?:운행|가동)',text)) and not re.match(NEG,text[match.end():]):
        put('days',float(match[1].replace(',','')),match[0],SPECS['days'][0])
    for key,after in (('full_count',r'모두|전부|전량|전체'),('priority_count',r'부터|우선|먼저')):
        for match in re.finditer(NUMBER+r'\s*대\s*(?:'+after+r')',text):
            if re.match(TAIL,text[match.end():]):
                raise ValueError('전환 대수에는 안별로 적용할 숫자 하나가 필요합니다.')
            if not re.match(NEG,text[match.end():]):
                put(key,float(match[1].replace(',','')),match[0],SPECS[key][0])
    match = re.search(r'(?:대당\s*)?하루\s*운행(?:이|을)?\s*(한|두|세|네|[0-9]+(?:\.[0-9]+)?)\s*(?:번|회)(?:씩)?\s*(?:줄|감소)',text)
    if match and not re.match(NEG,text[match.end():]):
        value = {'한':1,'두':2,'세':3,'네':4}.get(match[1])
        put('lost_trips',value if value is not None else float(match[1]),match[0],SPECS['lost_trips'][0])
    return proposals


def try_respond(previous,text,regions,*,config=None):
    from .policy_explanations import VERSION, classify, explain_only, mixed, render

    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = CONVERSION.search(text) if TRUCK.search(text) and PORT.search(text) and ROAD_SCOPE.search(text) else None
    if not (active or opening) or EXIT.search(text):
        return None
    card = classify(text,(old.get('explanation') or {}).get('card'))
    explain = (card=='freight_operating_days' and re.search(r'운행하는\s*날|(?:운행|가동)\s*일(?:수|은|이|을)',text) or
               card=='freight_distance_priority' and re.search(r'왜|이유|원리',text)) and not mixed(text)
    if explain and not active and old.get('route'):
        return explain_only(old,text,card,regions)
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    place,quote,issue = _place(text,regions)
    region_text = re.sub(r'\s*변경(?:해\s*(?:줘요?|주세요)|합니다)?[.!?]?\s*$', '', text)
    region_reply = place and (is_region_reply(region_text,place['code'],regions) if 'code' in place else
                              is_region_reply(region_text,'whole',[dict(code='whole',name=place['name'])]))
    if not (opening or region_reply or re.search(r'(?:대상\s*)?지역\s*(?:은|을|:)',text)):
        place,quote,issue = None,None,None

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    before = deepcopy(old['fields']) if active else {}
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=before,question=question,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary, keys=(), prompt='', choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 차량군의 운행과 배출 범위를 맞춥니다.')
        if explain:
            summary = '\n\n'.join(filter(None,(render(card),summary)))
            state['explanation'] = dict(version=VERSION,card=card,
                                        numeric_request_preserved=card=='freight_operating_days' and 'days' in state['fields'])
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if old.get('result') and active:
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue:
            return hold(str(issue))
        proposals = _extract(text,pending,place,quote,opening)
        if not proposals:
            return None
        updates = {key:row['value'] for key,row in proposals.items()}
        fields = deepcopy(before) or {'view':'compare'}
        if place and fields.get('place') not in (None,place['name']):
            fields = {'view':fields['view']}
        if {'grid_plant','generation'}&updates.keys() and 'grid' not in updates:
            fields.pop('grid',None)
        if 'grid_plant' in updates and 'generation' not in updates:
            fields.pop('generation',None)
        if 'road_reference' in updates and 'common_nox' not in updates:
            fields.pop('common_nox',None)
        fields.update(updates)
        previous_work=(old.get('result') or {}).get('document',{}).get('work',{}) if active else {}
        power=previous_work.get('power')
        saved_power=power if power and power['plant']==fields.get('grid_plant') else None
        accepted = select(text,list(proposals.values()),
            '확인할 조건은 각 안의 전환 대수, 실제 연간 운행일, 일평균 주행거리, NOx 계수, 충전 전력, 운행 회차입니다. 서로 다른 단위를 합치거나 원문에 없는 운행조건을 만들지 마세요.',
            config) if config is not None else []
        calculated = build(fields,question,power_reference=saved_power)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 입력을 모두 확인하지 못했습니다. 바꿀 조건과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=fields,result=calculated if not explain or calculated['metrics'] else None)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 조건과 단위 확인')
                       for row in accepted])
    return finish(calculated['summary'],*next_input(fields,calculated['document']['work']))
