"""Clarify and ground a descriptive observation window before computing."""

from copy import deepcopy
from datetime import date
import re

from clicomap.data_access.policy_window import FACILITY_REGION, load_window
from clicomap.reporting.policy_window import DEFAULT_DAYS, KIND, build

from .conversation_state import archive_result, result_revision
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .source_selection import select


OBSERVATION = re.compile(r'농도|미세\s*먼지|PM\s*2[.]5', re.I)
ANCHOR = re.compile(r'기준\s*일|(?:시행|도입|시작)\s*(?:일|전후|된\s*날|한\s*날)|전\s*후')
CHART = re.compile(r'관측|그래프|시계열|풍속')
AMBIENT = re.compile(r'대기\s*질|대기\s*농도|PM\s*2[.]5|풍속|농도\s*관측\s*그래프',re.I)
FORECAST = re.compile(r'예측|전망|가상\s*시나리오|미시행|미적용')
OBSERVED_ONLY = re.compile(r'실측(?:\s*자료|값)?(?:으?로)?\s*만|재분석(?:은|을)?\s*(?:제외|빼)')
INCLUDE_WIND = re.compile(r'풍속\s*재분석(?:도|을)?\s*(?:다시\s*)?(?:포함|사용|보여)|재분석(?:도|을)?\s*(?:다시\s*)?포함')
FACILITY = re.compile(r'청주(?:권|시)?\s*(?:광역\s*)?소각\s*(?:장|시설|로)|푸르미')
DATE = re.compile(r'(?<!\d)(20\d{2})(?:\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일|'
                  r'([-/\.])(\d{1,2})\4(\d{1,2})(?!\d))')
WINDOW = re.compile(r'(?:전\s*후|앞\s*뒤)(?:로|에)?\s*(?:각각\s*|각\s*)?(\d{1,3})\s*일|'
                    r'(\d{1,3})\s*일\s*씩')
RESET = re.compile(r'새\s*질문|처음부터')
NEGATED = re.compile(r'\s*(?:(?:이|가|은|는)?\s*(?:아니라|말고|대신)|(?:을|를)?\s*제외)')
REFERENT = re.compile(r'이\s*정책|아까\s*(?:분석|정책)|방금\s*(?:분석|정책)')
SHORT_EDIT = re.compile(r'(?:그럼\s*)?(?:[!?.,]|\s|@|그리고|이고|이요|예요|이에요|입니다|으로|로|만|에서|아니라|말고|대신|'
                        r'앞뒤|전후|같이|바꿔|변경|정정|줄여|늘려|해|줘|주세요|요|봐|보여|비교|시설|가동량|처리량|씩)*')


def _dates(text):
    valid = [m for m in DATE.finditer(text) if not NEGATED.match(text,m.end())]
    return [(date(int(m[1]),int(m[2] or m[5]),int(m[3] or m[6])),m[0]) for i,m in enumerate(valid)
            if i+1==len(valid) or not re.fullmatch(r'\s*에서\s*',text[m.end():valid[i+1].start()])]


def _region_quote(place,text):
    return next((name for name in reversed(place['name'].split()) if name in text),text)


def _previous_region(state):
    result = state.get('result') or {}
    fields = result.get('adapter_request',{}).get('fields',{})
    doc = result.get('document') or {}
    value = (doc.get('request') or {}).get('region') or fields.get('region') or fields.get('place')
    return value.get('code') if isinstance(value,dict) else value


def try_respond(state,text,regions,*,config=None):
    from .conversation import _say, new_state
    from .road_hourly_question import matches_named_case

    if matches_named_case(text):
        return None

    old = state or {}
    active = old.get('route')==KIND and not RESET.search(text)
    opening = bool(OBSERVATION.search(text) and ANCHOR.search(text) and CHART.search(text) and
                   AMBIENT.search(text) and not FORECAST.search(text))
    facility = FACILITY.search(text)
    observed_only, include_wind = OBSERVED_ONLY.search(text), INCLUDE_WIND.search(text)
    if not (opening or active):
        return None
    region, issue = resolve(text,regions)
    remaining = re.sub(r'[12]\s*호기','@',FACILITY.sub('@',WINDOW.sub('@',DATE.sub('@',text))))
    has_edit = not FORECAST.search(text) and (remaining!=text and SHORT_EDIT.fullmatch(remaining) or
                DATE.search(text) and re.search(r'기준일|그래프|표시할\s*날',text) or
                WINDOW.search(text) and re.search(r'전후|앞뒤',text) and not FORECAST.search(text) or
                facility and re.search(r'가동|처리량|호기',text) or
                observed_only or include_wind)
    if not (opening or has_edit or (region and is_region_reply(text,region,regions)) or
            (issue and len(text)<32 and re.search(r'시|지역|구|군',text))):
        return None

    answer = deepcopy(state or new_state())
    if answer.get('result') is not None:
        answer['result_revision'] = result_revision(answer)
    answer['revision'] += 1
    answer['messages'].append(dict(role='user',content=text))
    answer.pop('ai_reply',None)
    answer.pop('source_review',None)
    answer['extraction'] = dict(message=text,interpreter='local',ai_updates={},applied_fields={})

    def ask(prompt):
        if not old.get('route') and not old.get('result'):
            answer['route'] = KIND
        answer.update(view_request='대화',clarification=dict(
            prompt=prompt,choices=[],reason='같은 시군구·날짜 자료를 연결하려면 확인이 필요합니다.'))
        return _say(answer,prompt)

    fields = deepcopy(old.get('fields',{})) if active else {}
    items = []

    def set_input(key,label,value,quote):
        fields[key] = value
        items.append(dict(key=key,label=label,value=value,quote=quote))

    if issue:
        return ask(str(issue))
    explicit_region = region
    if region is None:
        region = ((fields.get('place') or {}).get('code') or
                  (_previous_region(old) if REFERENT.search(text) else None))
    if facility and explicit_region is None:
        region = FACILITY_REGION
    if region and (place := next((dict(code=x['code'],name=x['name']) for x in regions if x['code']==region),None)):
        if explicit_region:
            set_input('place','대기질과 풍속을 조회할 시군구',place,_region_quote(place,text))
        else:
            fields['place'] = place
        if region!=FACILITY_REGION:
            fields.pop('furnaces',None)
    if facility and region!=FACILITY_REGION:
        return ask('청주권 광역소각시설의 공개 가동량은 청주시 흥덕구에 연결됩니다. 대기질·풍속도 흥덕구로 볼까요?')
    if facility:
        set_input('furnaces','공개 처리량을 연결할 시설의 호기',['1호기','2호기'],facility[0])
    if fields.get('furnaces'):
        selected = list(re.finditer(r'(?<!\d)([12])\s*호기',text))
        if selected:
            # One proposal per field keeps replacements atomic.
            items = [item for item in items if item['key']!='furnaces']
            tail = [m for m in selected if not NEGATED.match(text,m.end())]
            if tail:
                set_input('furnaces','비교할 소각시설 호기',sorted({m[1]+'호기' for m in tail}),
                          text[tail[0].start():tail[-1].end()])
    if opening:
        signal = ANCHOR.search(text)
        items.append(dict(key='intent',label='조회 목적',value='기준일 전후 일별 자료 비교',quote=signal[0]))
    try:
        dates = _dates(text)
        if len({value for value,_ in dates})>1:
            return ask('그래프 기준일을 하나만 알려주세요. 날짜 형식은 2025-01-13처럼 입력할 수 있습니다.')
        if dates:
            anchor,quote = dates[0]
            if not 2001<=anchor.year<=2098:
                raise ValueError
            set_input('anchor','기준일 · 한국 표준시',anchor.isoformat(),quote)
    except ValueError:
        return ask('존재하는 날짜를 연도·월·일로 알려주세요. 예를 들어 2025-01-13처럼 입력할 수 있습니다.')
    windows = [(int(m[1] or m[2]),m[0]) for m in WINDOW.finditer(text) if not NEGATED.match(text,m.end())]
    if windows:
        width,quote = windows[0]
        if len({value for value,_ in windows})>1 or not 1<=width<=31:
            return ask('비교 기간은 기준일 전후 같은 일수로, 각각 1~31일 중 하나를 알려주세요.')
        set_input('days','전과 후에 각각 적용할 달력일수',width,quote)
    if observed_only and include_wind:
        return ask('풍속 재분석을 포함할지, 실측·시설 공개 기록만 볼지 선택해 주세요.')
    if observed_only or include_wind:
        set_input('include_wind','ERA5 재분석 풍속 포함',bool(include_wind),(observed_only or include_wind)[0])

    if config is not None and items:
        try:
            selected = select(text,items,'사용자가 명시한 기준일, 전후 각각의 달력일수, 대상 지역과 시설만 확인하세요. '
                              '기준일을 실제 시행일로 단정하거나 농도·풍속·가동값을 생성하지 마세요.',config)
        except ProviderError as error:
            answer['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
            return ask('AI가 이번 조건을 확인하지 못했습니다. 이전 분석은 그대로 열 수 있습니다. 바꿀 지역·기준일·일수를 다시 입력해 주세요.')
        applied = {row['key']:row['value'] for row in selected}
        answer['extraction'].update(interpreter='compatible_llm',ai_updates=applied,applied_fields=applied,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                            reason='이번 질문의 날짜·일수·지역·시설을 원문과 대조') for row in selected])

    prior = old.get('question','')+'\n' if active else ''
    question = (prior+text)[-4000:]
    result = None
    if fields.get('place') and 'anchor' in fields:
        try:
            snapshot = load_window(fields['place']['code'],date.fromisoformat(fields['anchor']),
                                   fields.get('days',DEFAULT_DAYS),fields.get('furnaces',()),
                                   include_wind=fields.get('include_wind',True))
            result = build(fields,snapshot,question)
        except (OSError,ValueError) as error:
            return ask('자료를 확인할 수 없어 이번 전후 비교를 보류했습니다. '+str(error))
    archive_result(answer)
    answer.update(route=KIND,fields=fields,question=question,result=result,clarification=None,view_request='대화')
    if not fields.get('place'):
        return ask('어느 시도·시군구의 전후 관측을 볼까요? 지역을 알려주세요.')
    if 'anchor' not in fields:
        return ask('그래프에 표시할 기준일을 연도·월·일로 알려주세요. 기간을 따로 말하지 않으면 기준일 전후 7일씩 봅니다.')
    answer['view_request'] = '결과'
    return _say(answer,result['summary'])
