"""Ground school-bus replacement and follow-up inputs in the current utterance."""

from copy import deepcopy
import re

from clicomap.planning.school_bus_transition import CAPSS_CHOICE, CAPSS_DIESEL, EV_CHOICE, LPG_CHOICE, SPECS, YEAR_CHOICE, next_input
from clicomap.reporting.school_bus_transition import KIND, build
from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET
from .sweeping_trial_question import SCALAR, _values


SCHOOL_BUS = re.compile(r'(?:어린이\s*)?통학\s*(?:버스|차량|승합)')
REPLACEMENT = re.compile(r'교체|전환|신차')
YEAR = re.compile(r'(?:실적용연식|배출계수.{0,12}연식|제작\s*연도).{0,38}(?:다르|다른|어느|어떤|차이|기준)')
COST = re.compile(r'별도\s*열|(?:보조금|구매\s*총액|총비용).{0,20}(?:구분|분리|별도|비교|표)')
VACATION = re.compile(r'방학.{0,16}(?:빼|뺀|제외)|학기\s*중만|휴교일.{0,12}(?:빼|제외)')
EXIT = re.compile(r'공회전\s*단속|도로\s*청소|항만\s*화물차|보일러|다른\s*정책')
ALTERNATIVES = {'lpg':r'\bLPG\s*(?:차|차량)?','ev':r'전기\s*(?:차|차량|승합|버스)'}
KM = r'km(?:\s*/\s*(?:대·년|대·연|년|대))?'
WON = r'원(?:\s*/\s*대)?'
LABELS = {
    'annual_km':(r'(?:대당\s*)?연간\s*(?:대당\s*)?(?:주행\s*거리)?',KM),
    'vacation_km':(r'(?:대당\s*)?방학(?:기간|\s*중)?\s*(?:대당\s*)?(?:주행(?:\s*거리)?)?',KM),
    'term_km':(r'(?:대당\s*)?학기\s*(?:중|중에)?\s*(?:대당\s*)?(?:주행(?:\s*거리)?)?',KM),
    'diesel':(r'(?:교체\s*전|기존)?\s*경유(?:차|차량)?\s*(?:직접\s*)?NOx\s*(?:배출\s*)?계수',r'g\s*/\s*km'),
    'lpg':(r'(?:교체\s*후)?\s*LPG(?:차|차량)?\s*(?:직접\s*)?NOx\s*(?:배출\s*)?계수',r'g\s*/\s*km'),
    'speed':(r'(?:같은\s*노선의\s*)?(?:평균\s*차속|평균\s*속도)',r'km\s*/\s*h'),
    'budget':(r'(?:공통\s*)?(?:예산\s*한도|총\s*예산)',WON),
    'manufacture_year':(r'(?:기존\s*차량\s*)?(?:실제\s*)?제작\s*(?:연도|년도|연식)',r'년(?:식)?'),
    'factor_year':(r'(?:기존\s*)?(?:배출\s*)?계수(?:표)?\s*(?:실적용\s*연식|적용\s*연식|연식|기준\s*연도)',r'년(?:식)?'),
}
for _key,_alternative in ALTERNATIVES.items():
    LABELS.update({
        _key+'_count':(rf'{_alternative}\s*(?:교체\s*)?(?:대수)?',r'대'),
        _key+'_price':(rf'{_alternative}\s*(?:대당\s*)?(?:차량\s*)?(?:구매가|구매\s*단가|차량가|가격)',WON),
        _key+'_grant':(rf'{_alternative}\s*(?:대당\s*)?(?:공공\s*)?보조금',WON),
    })


def _extract(text,pending,place,place_quote,opening):
    proposals = {}

    def put(key,value,quote,label):
        if key in proposals and proposals[key]['value']!=value:
            raise ValueError(label+'에 적용할 값을 하나로 알려주세요.')
        proposals[key] = dict(key=key,value=value,quote=quote,label=label)

    if place:
        put('place',place['name'],place_quote,'대상 지역')
    modes = (('year',YEAR),('vacation',VACATION),('costs',COST))
    for mode,pattern in modes:
        if match:=pattern.search(text):
            put('view',mode,match[0],'검토 목적')
            break
    if 'view' not in proposals and (opening or (match:=re.search(r'전체\s*비교|감축\s*(?:다시\s*)?비교',text))):
        put('view','compare',opening[0] if opening else match[0],'교체안 비교')
    if match:=re.search(r'같은\s*예산|동일\s*예산|공통\s*예산',text):
        put('wants_budget',True,match[0],'동일 예산 한도 비교')
    if match:=re.search(r'학교(?:가|에서)?\s*(?:제공|제출|기록)|학교\s*(?:운행\s*)?(?:원장|일지|기록)',text):
        if not re.match(NEG,text[match.end():]): put('school_log',True,match[0],'학교에서 제공했다고 명시한 주행자료')
    lines = text.splitlines()
    for phrase,key,value,label in ((LPG_CHOICE,'lpg_reference',True,'공표 LPG 정액 선택'),
                                   (EV_CHOICE,'ev_ceiling',True,'전기 대형 차급 상한 선택'),
                                   (YEAR_CHOICE,'same_cohort',True,'실적용 구간 확인'),
                                   ('공공 보조금 기준','budget_basis','public','공통 예산의 기준'),
                                   ('차량 구매 총액 기준','budget_basis','purchase','공통 예산의 기준')):
        # Budget basis also appears next to a labelled budget in natural follow-ups.
        if phrase in lines or key=='budget_basis' and phrase in text and not re.match(NEG,text[text.index(phrase)+len(phrase):]):
            put(key,value,phrase,label)
    for key,row in CAPSS_DIESEL.items():
        choice = CAPSS_CHOICE.format(size=row[0])
        if choice in lines:
            put('capss_class',key,choice,'검토한 차종·연식의 CAPSS 참고식')
    for key,(pattern,unit) in LABELS.items():
        label,label_unit,_ = SPECS[key]
        for value,quote in _values(text,pattern,unit,MONEY_NUM if label_unit=='원' else SCALAR,bare=pending==(key,)):
            if (key.endswith(('_km','_price','_grant')) and not re.search(r'대당|/\s*대',quote)
                    and (pending!=(key,) or re.search(r'전체\s*(?:차량|차량군)|차량군\s*합계|전체\s*합계|총\s*주행거리',text))):
                raise ValueError(label+'에 차량 한 대의 값과 전체 합계 중 어느 쪽을 말했는지 확인해 주세요.')
            if label_unit in ('원','대','년') and value.is_integer():
                value = int(value)
            put(key,value,quote,label)
    if not {'lpg_price','ev_price'}.isdisjoint(proposals) or not {'lpg_grant','ev_grant'}.isdisjoint(proposals):
        if 'view' not in proposals:
            first = next(row for key,row in proposals.items() if key.endswith(('_price','_grant')))
            put('view','costs',first['quote'],'구매비와 보조금 비교')
    if any(key.endswith('_km') for key in proposals) and (match:=re.search(r'주행\s*거리.{0,24}가정|거리\s*가정|가정(?:해서|으로|치)',text)):
        proposals.pop('school_log',None)
        put('school_log',False,match[0],'시나리오 주행거리')
    return proposals


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not re.search(RESET,text)
    opening = SCHOOL_BUS.search(text) if REPLACEMENT.search(text) else None
    if not (active or opening) or EXIT.search(text):
        return None
    place,place_quote,issue = _place(text,regions)
    location = re.sub(r'\s*변경(?:해\s*(?:줘요?|주세요)|합니다)?[.!?]?\s*$', '', text)
    region_reply = bool(place and is_region_reply(location,place.get('code','whole'),regions if 'code' in place else [dict(code='whole',name=place['name'])]))
    if not (opening or region_reply or re.search(r'(?:대상\s*)?지역\s*(?:은|을|:)',text)):
        place,place_quote,issue = None,None,None
    pending = tuple((old.get('pending_recheck') or {}).get('keys',())) if active else ()
    before = deepcopy(old['fields']) if active else {}

    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=before,question=question,revision=saved['revision']+1,history=saved['history'],
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def finish(summary, keys=(), prompt='', choices=()):
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin='model_missing_input')
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 학교 주행범위와 예산 기준을 맞춥니다.')
        state['messages'].append(dict(role='assistant',content=' '.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if old.get('result') and active:
            state.update(result=old['result'],result_revision=result_revision(old))
        return finish('',pending or ('conditions',),prompt)

    try:
        if issue: return hold(str(issue))
        proposals = _extract(text,pending,place,place_quote,opening)
        if not proposals: return None
        updates = {key:row['value'] for key,row in proposals.items()}
        fields = deepcopy(before) or {'view':'compare'}
        if place and fields.get('place') not in (None,place['name']): fields = {'view':fields['view']}
        if {'manufacture_year','factor_year'}&updates.keys(): fields.pop('same_cohort',None)
        if 'lpg_reference' in updates: fields.pop('lpg_grant',None)
        if 'ev_ceiling' in updates: fields.pop('ev_grant',None)
        fields.update(updates)
        accepted = select(text,list(proposals.values()),
            '통학버스 교체 대수, 대당 연간·학기·방학 주행거리, 보조금과 구입가, 제조연도와 표의 적용연식을 구분하세요. 원문에 없는 값은 보충하지 마세요.',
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
