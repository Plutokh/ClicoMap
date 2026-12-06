"""Ground berth activities and a two-alternative cost comparison in the current turn."""

from copy import deepcopy
import re

from clicomap.data_access.ulsan_shore_use import SITES, TOTAL
from clicomap.reporting.shore_berth import INTEGERS, KIND, LABELS, MEASURED_TIMES, MONEY, PERSPECTIVES, TITLES, build, missing

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, LAND, PORT, PRICE_YEAR, RESET, TAIL
from .source_selection import select


PREPARATION = r'(?:전력\s*)?접속\s*준비(?:\s*시간)?'
SHORT_PREPARATION = r'(?:(?:전력\s*)?접속\s*)?준비(?:\s*시간)?'
BERTH = r'부두|선석|접안|정박'
SHIP = rf'유조선|탱커|예인선|선박|{LAND}'
GROUND = r'\s*(?:인\s*것\s*같|인지|일까요|인가요|아닙니다|아니에요)'
HOURS = r'시간(?!\s*(?:/\s*(?:년|월)|씩))'
SHORT_TIME = rf'(?P<unit>시간|분)(?:(?<=시간)\s*(?P<minutes>{NUM})\s*분)?(?!\s*(?:/\s*(?:년|월)|씩))'
BASE_SIDE = r'(?:기준|기존|개선\s*전)(?:에는|의)?'
NEW_SIDE = r'(?:개선|변경|단축)\s*후(?:에는|의)?'
MEASURED = r'실제(?:로)?|실측(?:한)?|계측(?:한)?'
CONNECTION_EVENT = r'(?:(?:육상\s*)?전력\s*)?(?:연결|접속|공급)'
USE_PLAN = re.compile(r'(?:실제\s*(?:연결|접속)\s*시간|실측값)(?:은|을)?\s*(?:대신|빼고|말고|제외(?:하고)?)\s*'
                      rf'{SHORT_PREPARATION}\s*(?:시나리오|가정)(?:으?로)?\s*(?:다시\s*)?(?:계산|비교)(?:해\s*(?:줘|주세요))?[.!]?$')
FACTOR = r'(?:g\s*/\s*kWh|kg\s*/\s*MWh)(?![A-Za-z])'
TUG = r'예인선(?:\s*전동화)?'
AMP = rf'(?:유조선\s*)?(?:{LAND})'
PERSPECTIVE_WORDS = {
    'operator': r'항만\s*(?:공사|운영자|운영사)(?:\s*(?:부담|계정|장부|기준))|항만\s*운영자\s*부담',
    'public': r'공공\s*(?:지출|부담)(?:\s*(?:기준|장부))?',
    'resource': r'(?:전체|사회적)\s*자원\s*비용',
}
CHOICES = ('항만 운영자 부담 기준', '공공 지출 기준', '전체 자원비용 기준')
USAGE = r'(?:전력(?:의)?\s*)?(?:실제\s*)?(?:사용|이용|공급)\s*(?:량|실적)|공표\s*전력량'
USAGE_YEAR = re.compile(r'(?<!\d)((?:19|20|21)\d{2})\s*년(?!\s*(?:치|간))')
SITE_NAMES = {**{site:site for site in SITES if site!=TOTAL},
              '임시정계지':'신항 작업부두', '예부선정계지':'온산항 예부선정계지'}
SITE_PATTERN = re.compile('|'.join(re.escape(site).replace(r'\ ',r'\s*')
                                   for site in sorted(SITE_NAMES,key=len,reverse=True)))
TOTAL_PATTERN = re.compile(r'울산항(?:\s*전체|\s*총계|(?:\s*공표)?\s*합계)')


def _pattern(label, key, unit):
    number = MONEY_NUM if key in MONEY else NUM
    return re.compile(rf'(?:{label}){ATTACH}(?P<value>{number})\s*(?:{unit})',re.I)


STATED = {
    'stay': _pattern(r'(?:회당\s*)?(?:평균\s*)?(?:접안|정박|체류)\s*시간', 'stay', HOURS),
    'setup': _pattern(rf'(?:기준\s*|기존\s*)?{PREPARATION}(?:에)?', 'setup', SHORT_TIME),
    'alternative': _pattern(rf'{NEW_SIDE}\s*{SHORT_PREPARATION}', 'alternative', SHORT_TIME),
    'release': _pattern(r'(?:두\s*경우\s*)?(?:공통\s*)?(?:연결\s*|접속\s*)?해제\s*시간', 'release', SHORT_TIME),
    'before_connected': _pattern(rf'{BASE_SIDE}\s*(?:회당\s*)?(?:{MEASURED})\s*{CONNECTION_EVENT}\s*시간', 'before_connected', SHORT_TIME),
    'after_connected': _pattern(rf'{NEW_SIDE}\s*(?:회당\s*)?(?:{MEASURED})\s*{CONNECTION_EVENT}\s*시간', 'after_connected', SHORT_TIME),
    'berth_calls': _pattern(r'(?:한\s*(?:선석|부두)의?\s*)?연간\s*전체\s*접안(?:\s*횟수)?', 'berth_calls', r'회'),
    'amp_calls': _pattern(rf'연간\s*(?:{LAND})(?:을|를)?\s*(?:(?:실제로?\s*)?(?:이용|사용|접속)(?:하는|할|한)?\s*)?(?:접안\s*)?(?:횟수|건수)?',
                          'amp_calls', r'회'),
    'displaced_kw': _pattern(r'육상전력으로\s*(?:실제로?\s*)?대체(?:되는|할|하는)\s*(?:선내\s*)?전기\s*부하'
                             r'|대체(?:되는|할|하는)?\s*(?:선내\s*)?전기\s*부하', 'displaced_kw', r'kW(?![A-Za-z])'),
    'ship_factor': _pattern(r'(?:선내|보조\s*엔진)\s*전기\s*생산(?:량)?\s*(?:기준\s*)?NOx\s*(?:배출\s*)?계수',
                            'ship_factor', FACTOR),
    'grid_factor': _pattern(r'소비단\s*전력\s*NOx\s*(?:배출\s*)?계수', 'grid_factor', FACTOR),
    'years': _pattern(r'평가\s*기간|처음|향후', 'years', r'년(?!\d)'),
    'shore_initial': _pattern(rf'{AMP}\s*(?:초기비|초기\s*(?:투자|설치)비|설치\s*비용)', 'shore_initial', r'원(?!\s*/)'),
    'tug_initial': _pattern(rf'{TUG}\s*(?:초기비|초기\s*(?:투자|설치)비|설치\s*비용)', 'tug_initial', r'원(?!\s*/)'),
    'shore_annual': _pattern(rf'{AMP}\s*연간\s*(?:순\s*)?운영\s*비', 'shore_annual', r'원(?:\s*/\s*년)?(?!\s*/)'),
    'tug_annual': _pattern(rf'{TUG}\s*연간\s*(?:순\s*)?운영\s*비', 'tug_annual', r'원(?:\s*/\s*년)?(?!\s*/)'),
    'budget': _pattern(r'(?:평가\s*기간\s*)?(?:총\s*)?예산(?:\s*한도)?', 'budget', r'원(?!\s*/)'),
    'shared': _pattern(r'(?:(?:평가\s*)?기간\s*)?공통\s*비(?:용)?(?:\s*합계)?', 'shared', r'원(?!\s*/)'),
    'berth_initial': _pattern(r'선석당\s*설치\s*비', 'berth_initial', r'원(?!\s*/)'),
    'berth_annual': _pattern(r'선석당\s*연간\s*유지(?:보수)?\s*비', 'berth_annual', r'원(?:\s*/\s*년)?(?!\s*/)'),
    'eligible': _pattern(r'(?:추가\s*가능한\s*)?(?:적격|설치\s*가능)\s*선석(?:\s*수)?', 'eligible', r'(?:곳|선석)'),
}
EXTRA = {
    'stay': (re.compile(rf'평균\s*(?P<value>{NUM})\s*시간\s*(?:머무|정박|접안)',re.I),),
    'alternative': (re.compile(rf'{SHORT_PREPARATION}{ATTACH}(?P<value>{NUM})\s*{SHORT_TIME}\s*(?:으?로)\s*(?:줄|단축|바뀌)',re.I),),
    'before_connected': (re.compile(rf'{BASE_SIDE}\s*(?:회당\s*)?(?:{MEASURED})\s*(?P<value>{NUM})\s*{SHORT_TIME}\s*(?:동안\s*)?{CONNECTION_EVENT}',re.I),),
    'after_connected': (re.compile(rf'{NEW_SIDE}\s*(?:회당\s*)?(?:{MEASURED})\s*(?P<value>{NUM})\s*{SHORT_TIME}\s*(?:동안\s*)?{CONNECTION_EVENT}',re.I),),
    'berth_calls': (re.compile(rf'연간\s*(?P<value>{NUM})\s*회(?:는|가|이고|입니다)?\s*(?:해당\s*)?'
                               r'(?:부두|선석)\s*한\s*곳의\s*(?:전체\s*접안\s*)?(?:횟수|접안)',re.I),),
}
BASIC_UNIT = dict(stay=HOURS,setup=SHORT_TIME,alternative=SHORT_TIME,release=SHORT_TIME,
                  before_connected=SHORT_TIME,after_connected=SHORT_TIME,berth_calls='회',amp_calls='회',
                  displaced_kw=r'kW',ship_factor=FACTOR,grid_factor=FACTOR,years='년',price_year='년',eligible='곳')
RECURRING = re.compile(r'(?:연간|매년|월간|매월|하루|회당)\s*$')


def _mentions_measured_time(text):
    return any(pattern.search(text) for key in MEASURED_TIMES for pattern in (STATED[key],*EXTRA[key]))


def _intent(text):
    if re.search(r'대용값|참고\s*계수',text) and re.search(r'연료|선박|접안',text):
        return 'reference'
    if re.search(r'예산|비용\s*한도',text) and re.search(r'선석\s*(?:수|몇\s*곳)|유지(?:\s*보수)?까지',text):
        return 'capacity'
    if re.search(TUG,text) and re.search(r'비용|비교',text) and re.search(LAND,text,re.I):
        return 'cost'
    if re.search(PREPARATION,text) and re.search(r'감축량|배출|단축\s*효과|시간.{0,16}(?:줄|단축)',text):
        return 'delay'
    if re.search(LAND,text,re.I) and re.search(r'감축|NOx|배출|비교',text,re.I) and _mentions_measured_time(text):
        return 'delay'
    return None


def _value(key, match):
    value = number_value(match['value'])
    groups = match.groupdict()
    if groups.get('unit')=='분':
        value /= 60
    if minutes := groups.get('minutes'):
        minutes = number_value(minutes)
        if not 0<=minutes<60:
            raise ValueError('시간 뒤의 분은 0분 이상 60분 미만으로 알려주세요.')
        value += minutes/60
    return int(value) if key in INTEGERS and value.is_integer() else value


def _inputs(text, intent, region, pending):
    items = {}
    def put(key,value,quote,label=None):
        if key in items and items[key]['value']!=value:
            raise ValueError((label or LABELS[key][0])+'을 한 가지로 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=label or LABELS[key][0])

    if region:
        name, quote = region
        put('region',name,quote,'대상 지역')
    if intent:
        put('intent',intent,text,'검토 목적')
    if USE_PLAN.fullmatch(text):
        put('time_basis','scenario',text,'준비시간 시나리오로 전환')
    for key,pattern in PERSPECTIVE_WORDS.items():
        if (match:=re.search(pattern,text)) and not re.match(NEG,text[match.end():]):
            put('perspective',key,match[0],'비용을 부담하는 장부')
    for year in PRICE_YEAR.finditer(text):
        if not re.match(NEG,text[year.end():]) and not re.match(GROUND,text[year.end():]):
            put('price_year',int(year[1]),year[0])
    for key, pattern in STATED.items():
        excluded = []
        if key=='setup':
            excluded.extend(match.span() for extra in EXTRA['alternative'] for match in extra.finditer(text))
            excluded.extend(match.span() for match in STATED['alternative'].finditer(text))
        matches = [match for p in (pattern,*EXTRA.get(key,())) for match in p.finditer(text)]
        for match in matches:
            if any(lo<match.end() and hi>match.start() for lo,hi in excluded):
                continue
            tail = text[match.end():]
            if re.match(NEG,tail) or re.match(GROUND,tail):
                continue
            if re.match(TAIL,tail):
                raise ValueError(LABELS[key][0]+'을 적용할 단일 값으로 알려주세요.')
            if key in ('budget','shared','shore_initial','tug_initial','berth_initial') and RECURRING.search(text[:match.start()]):
                raise ValueError(LABELS[key][0]+'은 연간이나 월간 금액과 구분해 알려주세요.')
            if key in ('setup','alternative') and re.match(r'\s*(?:이며|이고)?\s*(?:연결\s*)?해제(?:\s*까지)?\s*포함',tail):
                raise ValueError('준비와 해제에 드는 시간을 나눠 알려주세요. 두 경우의 차이가 준비시간에만 적용되는지 확인합니다.')
            put(key,_value(key,match),match[0])
    if len(pending)==1:
        key = pending[0]
        if key in LABELS and key not in items:
            if (number:=re.fullmatch(rf'(?P<value>{MONEY_NUM if key in MONEY else NUM})\s*'
                                     rf'(?:{BASIC_UNIT.get(key,"원")})\s*(?:입니다|이에요|이요|요)?[.!]?',text,re.I)):
                # An unlabeled number can only answer the one current question.
                put(key,_value(key,number),number[0])
    return list(items.values())


def _usage_inputs(text, opening):
    rows = [dict(key='intent',value='usage',quote=text,label='울산항 육상전력 사용실적')] if opening else []
    sites = {re.sub(r'\s+','',match[0]):match[0] for match in SITE_PATTERN.finditer(text)
             if not re.match(NEG,text[match.end():])}
    internal = {re.sub(r'\s+','',name):site for name,site in SITE_NAMES.items()}
    names = {internal[key]:quote for key,quote in sites.items()}
    if match:=TOTAL_PATTERN.search(text):
        names[TOTAL] = match[0]
    years = {int(match[1]):match[0] for match in USAGE_YEAR.finditer(text) if not re.match(NEG,text[match.end():])}
    if len(names)>1 or len(years)>1:
        raise ValueError('같은 공표표에서 먼저 조회할 부두와 연도를 하나씩 알려주세요.')
    for key,values,label in (('use_site',names,'공표 집계 부두'),('use_year',years,'공표 기준연도')):
        rows.extend(dict(key=key,value=value,quote=quote,label=label) for value,quote in values.items())
    return rows


def _merge(fields, updates):
    if updates.get('intent')=='usage' and fields.get('intent')!='usage':
        return updates
    if 'intent' in updates and updates['intent']!='usage' and fields.get('intent')=='usage':
        return updates
    keep = fields.copy()
    if 'time_basis' in updates:
        if updates.keys() & set(MEASURED_TIMES):
            raise ValueError('실제 연결시간 비교와 준비시간 시나리오 중 하나를 골라 주세요.')
        for key in MEASURED_TIMES:
            keep.pop(key,None)
        updates = {key:value for key,value in updates.items() if key!='time_basis'}
    if 'region' in updates and fields.get('region') not in (None,updates['region']):
        keep = {'intent':fields['intent']}
    if any(key in updates and keep.get(key) not in (None,updates[key]) for key in ('perspective','price_year')):
        for key in MONEY:
            keep.pop(key,None)
    return {**keep,**updates}


def try_respond(previous,text,regions,*,config=None):
    last = previous or {}
    active = last.get('route')==KIND and last.get('fields',{}).get('intent') in TITLES and not RESET.search(text)
    use_active = active and last.get('fields',{}).get('intent')=='usage'
    use_opening = bool(re.search(LAND,text,re.I) and re.search(USAGE,text)
                       and (re.search(r'울산항|매암부두|남화물양장|온산항',text) or use_active))
    # Prevent a request for a different port or subannual observations from inheriting an annual row.
    if use_active or use_opening:
        if re.search(r'부산항|인천항|당진항|광양항|평택항|여수항|목포항|군산항|포항항',text):
            return None
    intent = 'usage' if use_opening else _intent(text)
    opening = bool(intent and (
        re.search(BERTH,text) and re.search(SHIP,text,re.I) and re.search(PREPARATION,text)
        or intent=='delay' and _mentions_measured_time(text)
        or intent in ('cost','usage') or intent=='capacity' and re.search(LAND,text,re.I) and '선석' in text
    ))
    if not (opening or active):
        return None
    region, issue = resolve(text,regions)
    place = None
    if region:
        name = next(row['name'] for row in regions if row['code']==region)
        place = (name,text)
    elif port:=PORT.search(text):
        place = (port[1],port[0])
    pending = (last.get('pending_recheck') or {}).get('keys',()) if active else ()
    if not opening and active and re.search(r'보일러|경유\s*버스|공사장|소각장',text) and not re.search(SHIP,text,re.I):
        return None

    from .conversation import new_state
    saved = deepcopy(last or new_state())
    archive_result(saved)
    fields = saved['fields'] if active else {}
    state = new_state()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state.update(route=KIND,fields=deepcopy(fields),revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content, keys=(), prompt=''):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(CHOICES) if keys==('perspective',) else [],
                                         reason='전체 접안과 실제 이용 시간, 평가 기간과 비용 장부를 맞춥니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(prompt):
        if active and last.get('result'):
            state.update(result=last['result'],result_revision=result_revision(last))
        return reply('앞서 입력한 조건을 유지했습니다.' if active else '',tuple(pending),prompt)

    try:
        usage_turn = use_opening or use_active and not opening
        if usage_turn and re.search(r'\d+\s*월(?!간)|월별|월간|분기|개별\s*선박|특정\s*선박|시계열|일별',text):
            return hold('공개된 표의 범위는 부두별 연간 총사용량입니다. 요청한 세부 범위의 사용량은 별도 원장으로 확인해야 합니다.')
        if issue:
            return hold(str(issue)) if opening or place else None
        candidates = _usage_inputs(text,use_opening) if usage_turn else _inputs(text,intent,place,pending)
        if not candidates:
            if usage_turn:
                return None
            if active and re.search(r'횟수|가동|공급|시간|예산|대용값|비용|배출계수',text):
                return hold(missing(fields)[1] or '이번에 적용할 조건과 단위를 알려주세요.')
            return None
        updates = {row['key']:row['value'] for row in candidates}
        if fields.get('intent')=='delay' and any(key in fields for key in MEASURED_TIMES):
            if 'alternative' in updates and (change:=EXTRA['alternative'][0].search(text)):
                if not set(MEASURED_TIMES)&updates.keys() and 'time_basis' not in updates:
                    updates['time_basis'] = 'scenario'
                    candidates.append(dict(key='time_basis',value='scenario',quote=change[0],label='준비시간 단축 시나리오'))
        proposed = _merge(fields,updates)
        if place and fields.get('region') not in (None,place[0]) and (
            opening or region and is_region_reply(text,region,regions)
        ):
            question = text
            state['question'] = question
        instructions = ('전력 사용실적을 조회할 부두와 기준연도를 원문에서 골라 주세요.' if usage_turn else
                        '회당 접안·준비·해제와 실제 연결시간, 연간 전체·실제 이용 횟수를 구분하세요. '
                        '분으로 적은 시간의 후보는 시간으로 환산했습니다. 각 비용의 초기·연간·선석당 범위와 가격 연도를 원문과 대조하세요.')
        selected = select(text,candidates,instructions,
            config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 적용할 조건과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if selected:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=updates,applied_fields=updates,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='조건과 단위를 원문에서 확인')
                       for row in selected])
    return reply(result['summary'],*missing(proposed))
