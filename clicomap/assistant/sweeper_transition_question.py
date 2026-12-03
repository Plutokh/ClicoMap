"""Read sweeper operation, charging and cost inputs from the current message."""

from copy import deepcopy
import re

from clicomap.planning.sweeper_transition import MODES, PEMS_CHOICE, SPECS, SPECIES, next_input
from clicomap.reporting.sweeper_transition import KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET
from .sweeping_trial_question import SCALAR, _values


SWEEPER = re.compile(r'청소\s*차|분진\s*흡입차|고압\s*살수차')
RETROFIT = re.compile(r'저감\s*장치|\bDPF\b|\bSCR\b',re.I)
ELECTRIC = re.compile(r'전기\s*(?:청소\s*차|차|분진|트럭)|전기로\s*교체')
EXIT = re.compile(r'통학\s*버스|마을\s*버스|배달\s*(?:오토바이|이륜차)|다른\s*정책')
VIEWS = {
    'charging':r'한파|겨울.{0,16}충전|충전.{0,20}(?:공백|차질|교대|배차)|충전\s*일정',
    'activity':r'(?:총\s*)?주행\s*거리.{0,25}(?:작동|가동)\s*시간.{0,20}(?:구분|어떻게|분리)|원장\s*대조',
    'layers':r'(?:배출과|배출\s*[·,])\s*비용|단계별|전력.{0,20}(?:변동비|비용).{0,10}비교',
    'direct':r'직접\s*배출.{0,16}(?:유리|비교|감축|저감)|배기관.{0,20}다시\s*비교',
}
UNITS = {'km':'km','시간':r'시간|h','g/km':r'g\s*/\s*km','g/h':r'g\s*/\s*(?:h|시간)',
         'g/kWh':r'g\s*/\s*kWh','원/kWh':r'원\s*/\s*kWh','원/L':r'원\s*/\s*(?:L|리터)',
         '%':r'%|퍼센트','kWh':'kWh','kW':'kW','L':r'L|리터','원':'원','회':r'회|번','분':'분'}
ALIASES = {
    'km':r'(?:차량\s*)?총\s*주행\s*거리','work_km':r'(?:청소)?장치\s*(?:작동|가동|켠)\s*(?:중\s*)?(?:주행\s*)?거리',
    'travel_h':r'비청소\s*(?:구간\s*)?이동\s*시간','idle':r'(?:청소)?장치\s*(?:정지|끔|끄고|끈)\s*공회전(?:\s*시간)?',
    'work':r'청소\s*장치\s*(?:작동|가동)\s*시간','charges':r'(?:하루|교대\s*중)\s*충전\s*횟수',
    'shift':r'(?:하루\s*)?교대\s*시간','need_min':r'(?:예정|필요한)\s*(?:이동\s*[·ㆍ와과]\s*)?청소\s*시간',
    'charge_min':r'회당\s*(?:실제\s*)?충전\s*시간','overhead':r'회당\s*충전\s*(?:대기\s*[·ㆍ와과]\s*이동|대기)\s*시간',
}
COUNT = re.compile(r'(?:하루|교대\s*중)\s*(?P<count>\d{1,2}|한|두|세|네)\s*번\s*(?:충전|급속\s*충전)')
SMALL = {'한':1,'두':2,'세':3,'네':4}
DEM_NUMBER = r'\d{1,4}(?:\.\d+)?'
DEMANDS = re.compile(rf'(?:충전\s*사이\s*)?구간별\s*(?:필요\s*)?에너지\s*[:：]?\s*(?P<items>{DEM_NUMBER}(?:(?:,\s+|\s*/\s*){DEM_NUMBER}){{0,12}})\s*kWh',re.I)


def _extract(text,pending,place,place_quote,opening,prior):
    rows = {}

    def put(key,value,quote,label):
        if key in rows and rows[key]['value']!=value:
            raise ValueError(f'{label}에 적용할 값 하나를 알려주세요.')
        rows[key] = dict(key=key,value=value,quote=quote,label=label)

    if place:
        put('place',place['name'],place_quote,'대상 지역')
    for view,pattern in VIEWS.items():
        # Interpret purpose at opening or when the user asks for another analysis.
        if (opening or re.search(r'비교|평가|검토|보여|일정',text)) and (match:=re.search(pattern,text)):
            put('view',view,match[0],'검토 목적')
            break
    if 'view' not in rows and opening and not prior:
        put('view','direct',opening[0],'직접 배출 비교')
    if PEMS_CHOICE in text.splitlines():
        put('species','NOx',PEMS_CHOICE,'Caltrans 참고값의 물질')
        put('reference',True,PEMS_CHOICE,'Caltrans 실도로 구간별 대용값')
    if match:=re.search(r'(?:도로\s*)?재비산(?:\s*효과)?[는을은를]?\s*(?:별개|별도|제외|빼고)',text):
        put('outside_dust',True,match[0],'도로 재비산 별도 검토')
    for match in COUNT.finditer(text):
        token = match['count']
        if not re.match(NEG,text[match.end():]):
            put('charges',SMALL[token] if token in SMALL else int(token),match[0],SPECS['charges'][0])
    for key,(label,unit,_) in SPECS.items():
        pattern = re.escape(label).replace(r'\ ',r'\s*')
        if key in ALIASES:
            pattern = '|'.join((pattern,ALIASES[key]))
        for value,quote in _values(text,pattern,UNITS[unit],MONEY_NUM if unit.startswith('원') else SCALAR,bare=pending==(key,)):
            put(key,int(value) if unit in ('회','분','원') and value.is_integer() else value,quote,label)
        if unit=='분':
            for hours,quote in _values(text,pattern,UNITS['시간'],SCALAR,bare=pending==(key,)):
                put(key,hours*60,quote,label)
    if match:=DEMANDS.search(text):
        put('demands',[float(item) for item in re.split(r',\s+|\s*/\s*',match['items'])],match[0],'충전 사이 구간별 필요 에너지')
    for value,quote in _values(text,r'(?:세\s*구간\s*|공통\s*)+(?:저감\s*장치\s*)?감축률',r'%|퍼센트'):
        for key,label in MODES.items():
            put(key+'_pct',value,quote,label+' 공통 장치 감축률')
    species = '|'.join(map(re.escape,SPECIES))
    for match in re.finditer(rf'(?:대상\s*물질|배출\s*물질|물질)(?:은|을|:)?\s*(?P<s>{species})|\b(?P<p>{species})\s*(?:배출|직접)',text,re.I):
        if not re.match(NEG,text[match.end():]):
            put('species',next(s for s in SPECIES if s.casefold()==(match['s'] or match['p']).casefold()),match[0],'대상 물질')
    if pending==('species',) and (match:=re.fullmatch(rf'({species})[ .!?]*',text,re.I)):
        put('species',next(s for s in SPECIES if s.casefold()==match[1].casefold()),match[0],'대상 물질')
    return rows


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = SWEEPER.search(text) if ELECTRIC.search(text) and (RETROFIT.search(text) or re.search(VIEWS['charging'],text)) else None
    if not (active or opening) or EXIT.search(text):
        return None
    place,quote,issue = _place(text,regions)
    location = re.sub(r'\s*변경(?:해\s*(?:줘요?|주세요)|합니다)?[.!?]?\s*$', '', text)
    reply = bool(place and is_region_reply(location,place.get('code','whole'),regions if 'code' in place else [dict(code='whole',name=place['name'])]))
    if not (opening or reply or re.search(r'(?:대상\s*)?지역\s*(?:은|을|:)',text)):
        place,quote,issue = None,None,None
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    prior = deepcopy(old['fields']) if active else {}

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
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 날의 운행 주기와 비용·배출 단위를 맞춥니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if old.get('result') and active:
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue:
            return hold(str(issue))
        proposals = _extract(text,pending,place,quote,opening,prior)
        if not proposals:
            return None
        updates = {key:data['value'] for key,data in proposals.items()}
        fields = deepcopy(prior) or {'view':'direct'}
        if place and fields.get('place') not in (None,place['name']):
            fields = {'view':fields['view']}
        if 'species' in updates and fields.get('species') not in (None,updates['species']):
            for key in ('travel_coeff','travel_hour_coeff','idle_coeff','work_coeff','travel_pct','idle_pct','work_pct','grid_coeff','reference'):
                fields.pop(key,None)
        if 'travel_coeff' in updates and 'travel_hour_coeff' in updates:
            raise ValueError('비청소 이동은 거리당 또는 시간당 계수 중 하나를 선택해 주세요.')
        for key,other in (('travel_coeff','travel_hour_coeff'),('travel_hour_coeff','travel_coeff')):
            if key in updates:
                fields.pop(other,None)
        if 'charges' in updates and fields.get('charges') not in (None,updates['charges']):
            fields.pop('demands',None)
        fields.update(updates)
        accepted = select(text,list(proposals.values()),
            '비청소 이동과 공회전, 청소장치 가동을 구분하세요. 교대 중 충전 횟수와 회당 실제 충전·대기시간, 한파 배터리 에너지를 각각 확인하세요. 행의 값과 단위는 원문에서 확인했습니다.',config) if config is not None else []
        result = build(fields,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('AI가 이번 조건을 확인하지 못했습니다. 바꿀 값과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=fields,result=result)
    if accepted:
        state['interpreter'] = 'compatible_llm'
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문에서 조건과 단위 확인') for row in accepted])
    return finish(result['summary'],*next_input(fields,result['document']['work']))
