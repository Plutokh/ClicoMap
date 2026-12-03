"""Bind a natural-language retrofit question to site-specific budget inputs."""

from copy import deepcopy
from datetime import date
import re

from clicomap.planning.burner_priority import KIND, PRIORITIES, SPECIES, next_input
from clicomap.planning.burner_schedule import INDIVIDUAL, UNIFORM
from clicomap.reporting.burner_priority import build
from .calendar_intake import extract as calendar_inputs
from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, number_value
from .provider import ProviderError
from .road_distance_range_question import _place
from .source_selection import select


RESET = re.compile(r'새\s*(?:질문|대화)|처음부터|다른\s*(?:사업|정책)')
BURNER = re.compile(r'버너|저녹스\s*연소기|저NOx\s*연소기',re.I)
RANKING = re.compile(r'가동률\s*(?:이|가)?\s*높(?:은|을)|고가동|교체\s*순위|가동률\s*순(?:서)?')
COUNT_FIRST = re.compile(r'(?:순서|가동률)(?:는|과|을|에)?\s*(?:상관없이|관계없이|무시)|(?:교체\s*)?(?:수량|대수|기수)\s*(?:를|을)?\s*최대|더\s*많은\s*버너')
INT = r'(?:\d{1,3}(?:,\d{3})+|\d+)'
RATE = rf'-?{INT}(?:\.\d+)?'
SEP = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
ORDINAL = {'첫':1,'첫째':1,'둘째':2,'두번째':2,'셋째':3,'세번째':3,'넷째':4,'네번째':4}
NUM_WORDS = {'한':1,'두':2,'세':3,'네':4,'다섯':5,'여섯':6}
SITE = re.compile(r'(?<![\dA-Za-z])(?P<site>\d{1,2}\s*번|[A-L]|첫째?|둘째|두\s*번째|셋째|세\s*번째|넷째|네\s*번째)\s*(?:공장|사업장)'+SEP,re.I)
MONTH = re.compile(r'(?<![\d-])(0?[1-9]|1[0-2])\s*월(?!\s*\d{1,2}\s*일)')
MONTH_RATE = re.compile(rf'\s*(?:에만|에는|만|에)?\s*(?:(?:최종\s*)?가동률{SEP})?({RATE})\s*(?:%|퍼센트)')
BASE_RATE = re.compile(rf'(?:(?:기준|평소|통상)\s*)?가동률{SEP}({RATE})\s*(?:%|퍼센트)')
FALLS = re.compile(r'\s*(?:에만|에는|만|에)?\s*가동(?:률)?(?:이|가|은|는)?\s*(?:줄|낮|떨어)')
NORMAL = re.compile(r'\s*(?:도|는|은|엔|에는|에)?\s*(?:기존|평소|정상)(?:의)?\s*(?:가동률|가동|수준)(?:로|으로|을|를)?\s*(?:유지|적용|해|계산|입니다)')
LOCAL_COST = re.compile(rf'(?:버너\s*)?(?:1\s*)?기\s*당\s*(?:교체\s*)?(?:시비|구비)(?:\s*부담(?:액)?|\s*지원(?:금)?)?{SEP}({MONEY_NUM})\s*원')
LOCAL_BUDGET = re.compile(rf'(?<!당\s)(?:시비|구비)(?:\s*(?:예산|한도|총액))?{SEP}({MONEY_NUM})\s*원')
CAPACITY = re.compile(rf'(?:(?:교체|설치)\s*(?:가능\s*)?(?:수량|대수)?{SEP}|버너{SEP})?({INT})\s*기(?!\s*당|\s*준|\s*에\s*당)')
POLLUTANTS = {'NOx':r'NOx|질소산화물','CO':r'(?<![A-Za-z0-9])CO(?![A-Za-z0-9])|일산화탄소',
              'PM10':r'PM\s*10(?:\b|(?=[을이가의·]))','PM2.5':r'PM\s*2\.5','SOx':r'SOx|황산화물'}
EFFECT_SCOPE = re.compile(r'감축|배출|효과|증가')
EXIT = re.compile(r'보일러\s*지원|도로\s*청소|육상전력|전기차|소각장|유기용제')
NEGATION = re.compile(r'\s*(?:은|는|가|이|을|를)?\s*(?:아니|말고|제외|대신)')
DELAY_INTENT = re.compile(r'(?:교체|설치|준공|가동|효과\s*시작).{0,30}(?:지연|늦|밀리|밀려|미루|미뤄)|(?:지연|늦|밀리|밀려|미루|미뤄).{0,18}(?:효과|감축|배출)')
DELAY_PERIOD = re.compile(rf'(?<![\d.])(?P<months>\d+|한|두|세|네|다섯|여섯)\s*(?:개월|달)\s*(?P<each>씩)?\s*(?:지연|늦|뒤로|밀|미루)')
DELAY_DURATION = re.compile(rf'지연\s*기간{SEP}(?P<months>\d+|한|두|세|네|다섯|여섯)\s*(?:개월|달)(?P<each>씩)?')
SCHEDULE_SCOPE = re.compile(r'(?:효과\s*)?(?:평가|비교)\s*(?:기간|창)|(?:평가|비교)할\s*겨울')
UNIFORM_TEXT = re.compile(r'모든\s*공장.{0,25}(?:같|동일|지연)|공장\s*(?:모두|전부).{0,25}(?:같|동일|지연)|(?:동일|같은)\s*(?:기간|개월\s*수)\s*지연|각\s*공장.{0,16}동일')
INDIVIDUAL_TEXT = re.compile(r'공장(?:별|마다).{0,24}(?:변경.{0,13}시작일|다른|다르게|각각의)')
DATE_WORD = r'(?<!\d)20\d{2}(?:-\d{2}-\d{2}|\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)'
SITE_DATES = {'planned':r'예정\s*(?:효과\s*)?(?:가동일|시작일|교체일|가동\s*시작일)',
              'delayed':r'(?:변경(?:\s*후)?|지연\s*후|실제)\s*(?:효과\s*)?(?:가동일|시작일|교체일|가동\s*시작일)'}
SCHEDULED = re.compile(rf'교체\s*(?:수량|확정)?{SEP}({INT})\s*기(?!\s*당)')


def _day(token):
    return date(*map(int,re.findall(r'\d+',token))).isoformat()


def _shared_schedule(text,prefix,prior,pending,put):
    same = UNIFORM_TEXT.search(text)
    separate = INDIVIDUAL_TEXT.search(text)
    if same and separate:
        raise ValueError('모든 공장의 효과 시작일을 같이 옮길지, 공장별 변경일을 입력할지 확인해 주세요.')
    explicit_bounds = False
    for boundary,label in (('start','시작일'),('end','종료일')):
        if match:=re.search(rf'(?:효과\s*)?(?:평가|비교)\s*{label}{SEP}({DATE_WORD})',prefix):
            put('schedule_'+boundary,_day(match[1]),match[0],'효과 비교 '+label)
            explicit_bounds = True
    part = next((clause for clause in re.split(r'(?<=[.?!])\s+|\n',prefix) if SCHEDULE_SCOPE.search(clause)),None)
    if part is None and not SITE.search(text) and pending and set(pending)<= {'schedule_start','schedule_end'}:
        part = text
    if not explicit_bounds and part and not any(re.search(label,part) for label in SITE_DATES.values()):
        periods,issues,_ = calendar_inputs(part)
        if issues:
            raise ValueError(issues[0])
        lone_end = pending==['schedule_end'] and re.fullmatch(rf'{DATE_WORD}(?:입니다|이에요)?[.!]?',part)
        for source,target in (('start','schedule_end' if lone_end else 'schedule_start'),('calendar_end','schedule_end')):
            if source in periods:
                put(target,periods[source],part,'효과 비교 '+('시작일' if source=='start' else '종료일'))
        if 'start_month' in periods:
            put('schedule_start',periods['start_month']+'-01',part,'효과 비교 시작월')
    if match:=re.search(rf'(?:모든\s*공장|전부|공통){SEP}{SITE_DATES["planned"]}{SEP}({DATE_WORD})',prefix):
        put('common_planned',_day(match[1]),match[0],'공통 예정 효과 시작일')
    if match:=DELAY_PERIOD.search(text) or DELAY_DURATION.search(text):
        token = match['months']
        value = int(token) if token.isdigit() else NUM_WORDS[token]
        put('schedule_delay_months',value,match[0],'지연 달력 개월')
        if not (same or separate):
            if prior.get('schedule_delay_rule')=='individual':
                raise ValueError('공장별 변경일을 고치거나, 모든 공장에 같은 지연 기간을 적용한다고 알려주세요.')
            suggested = prior.get('schedule_delay_rule') or ('pending' if match['each'] else 'uniform')
            put('schedule_delay_rule',suggested,match[0],'지연 적용 범위')
    if same:
        put('schedule_delay_rule','uniform',same[0],'모든 공장에 같은 개월 수')
    elif separate:
        put('schedule_delay_rule','individual',separate[0],'공장별 변경일')


def _site_id(token):
    token = re.sub(r'\s+','',token)
    if token.endswith('번'):
        return int(token[:-1])
    return ORDINAL[token] if token in ORDINAL else ord(token.upper())-ord('A')+1


def _budget_value(token):
    value = number_value(token)
    if value is None or value!=int(value):
        raise ValueError('원 단위의 시비 금액을 확인해 주세요.')
    return int(value)


def _rows(text,prior,pending,place,place_quote,opening):
    found = {}

    def put(key,value,quote,label):
        if key in found and found[key]['value']!=value:
            raise ValueError(label+'의 값을 한 가지로 확인해 주세요.')
        found[key] = dict(key=key,value=value,quote=quote.strip(),label=label)

    if place:
        put('place',place,place_quote,'평가 지역')
    delay_intent = DELAY_INTENT.search(text)
    delay_mode = bool(delay_intent or prior.get('mode')=='delay')
    sites = list(SITE.finditer(text))
    shared = text[:sites[0].start()] if sites else text
    if delay_intent and prior.get('mode')!='delay':
        put('mode','delay',delay_intent[0],'설치 지연 전후 비교')
    elif delay_mode and not delay_intent and (match:=re.search(r'시비\s*배정(?:을|으로)?\s*(?:다시|돌아|보여)',text)):
        put('mode','allocation',match[0],'시비 배정 보기')
    if delay_mode:
        _shared_schedule(text,shared,prior,pending,put)
    if match:=COUNT_FIRST.search(text):
        put('priority','count',match[0],PRIORITIES['count'])
    elif match:=RANKING.search(text):
        put('priority','load',match[0],PRIORITIES['load'])
    years = r'(?<!\d)(19\d{2}|20\d{2}|2100)\s*년'+(r'\s*기준' if delay_mode else r'(?!\s*간)')
    for match in re.finditer(years,text):
        if not NEGATION.match(text[match.end():]):
            put('year',int(match[1]),match[0],'가동률의 기준연도')
    if match:=re.search(rf'(?:공장|사업장)(?:\s*(?:수|은|는|이|가|:))?\s*({INT}|한|두|세|네|다섯|여섯)\s*곳',text):
        put('site_count',NUM_WORDS[match[1]] if match[1] in NUM_WORDS else int(match[1].replace(',','')),match[0],'비교할 공장 수')
    elif pending==['site_count'] and (match:=re.fullmatch(rf'({INT})\s*곳(?:입니다|이에요|요)?[.!]?',text)):
        put('site_count',int(match[1].replace(',','')),match[0],'비교할 공장 수')
    unit_amounts = list(LOCAL_COST.finditer(shared))
    for match in unit_amounts:
        if not NEGATION.match(shared[match.end():]):
            put('common_cost',_budget_value(match[1]),match[0],'공통 버너 1기당 시비')
    for match in LOCAL_BUDGET.finditer(text):
        if any(span.start()<=match.start()<span.end() for span in LOCAL_COST.finditer(text)) or NEGATION.match(text[match.end():]):
            continue
        put('budget',_budget_value(match[1]),match[0],'교체 사업 시비 한도')
    pollutants = set(prior.get('pollutants',()))
    if EFFECT_SCOPE.search(text) or pending==['pollutants']:
        for pollutant,pattern in POLLUTANTS.items():
            if (match:=re.search(pattern,text,re.I)) and not NEGATION.match(text[match.end():]) and pollutant not in pollutants:
                put('want_'+pollutant,True,match[0],pollutant+' 직접 배출 효과')

    for index,match in enumerate(sites):
        site = _site_id(match['site'])
        end = sites[index+1].start() if index+1<len(sites) else len(text)
        chunk = text[match.end():end]
        prefix,heading = f'site_{site}_',f'{site}번 공장 '
        month_spans = []

        def own(key,value,quote,label):
            stop = match.end()+chunk.index(quote)+len(quote)
            put(prefix+key,value,text[match.start():stop],heading+label)

        fixed = []
        if delay_mode:
            for scheduled in SCHEDULED.finditer(chunk):
                own('scheduled',int(scheduled[1].replace(',','')),scheduled[0],'두 시나리오에서 교체할 수량')
                fixed.append(scheduled.span())
            for key,label in SITE_DATES.items():
                if parsed:=re.search(rf'{label}{SEP}({DATE_WORD})',chunk):
                    own(key,_day(parsed[1]),parsed[0],'예정 효과 시작일' if key=='planned' else '변경 효과 시작일')

        for month in MONTH.finditer(chunk):
            tail = chunk[month.end():]
            if found_rate:=MONTH_RATE.match(tail):
                if NEGATION.match(tail[found_rate.end():]):
                    raise ValueError(heading+f'{int(month[1])}월에 적용할 최종 가동률을 알려주세요.')
                value, span = number_value(found_rate[1]),found_rate.end()
            elif fall:=FALLS.match(tail):
                value, span = 'lower_pending',fall.end()
            elif regular:=NORMAL.match(tail):
                value, span = 'baseline',regular.end()
            else:
                continue
            key = f'm{int(month[1])}'
            if value=='lower_pending' and prior.get(prefix+key)=='lower_pending':
                # The same qualitative clarification is still recorded, not applied to every month.
                value = prior[prefix+key]
            own(key,value,chunk[month.start():month.end()+span],f'{int(month[1])}월 가동률')
            month_spans.append((month.start(),month.end()+span))
        for base in BASE_RATE.finditer(chunk):
            if not any(lo<=base.start()<hi for lo,hi in month_spans) and not NEGATION.match(chunk[base.end():]):
                own('load',number_value(base[1]),base[0],'평소 가동률')
        for cap in CAPACITY.finditer(chunk):
            if not any(lo<=cap.start()<hi for lo,hi in fixed) and not NEGATION.match(chunk[cap.end():]):
                own('capacity',int(cap[1].replace(',','')),cap[0],'교체 가능 수량')
        for cost in LOCAL_COST.finditer(chunk):
            if not NEGATION.match(chunk[cost.end():]):
                own('cost',_budget_value(cost[1]),cost[0],'1기당 시비')
        for pollutant,pattern in POLLUTANTS.items():
            for rate in re.finditer(rf'(?:기\s*당\s*)?(?:정격\s*)?(?:{pattern})\s*(?:직접\s*)?배출률\s*(?:차이|전\s*(?:-|−)\s*후){SEP}({RATE})\s*kg\s*/\s*(?:h|시간)',chunk,re.I):
                if not NEGATION.match(chunk[rate.end():]):
                    own('rate_'+pollutant,number_value(rate[1]),rate[0],pollutant+' 정격 배출률 차이')
    if not sites and len(pending)==1 and re.fullmatch(r'site_\d+_(?:m\d+|load)',pending[0]):
        if match:=re.fullmatch(rf'(?:그\s*(?:달|때)(?:는|은|에는|엔)?\s*|(?:최종\s*)?가동률{SEP})?({RATE})\s*(?:%|퍼센트)(?:예요|입니다|요|로)?[.!]?',text):
            put(pending[0],number_value(match[1]),match[0],'직전 질문의 가동률')
    if not sites and len(pending)==1:
        if re.fullmatch(r'site_\d+_scheduled',pending[0]) and (match:=re.fullmatch(rf'({INT})\s*기(?:로요|입니다|예요|요)?[.!]?',text)):
            put(pending[0],int(match[1].replace(',','')),match[0],'직전 질문의 교체 수량')
        if re.fullmatch(r'site_\d+_(?:planned|delayed)',pending[0]) and (match:=re.fullmatch(rf'({DATE_WORD})(?:입니다|이에요|부터)?[.!]?',text)):
            put(pending[0],_day(match[1]),match[0],'직전 질문의 효과 시작일')
    if not found and opening:
        put('review',True,opening[0],'교체 예산 검토')
    return list(found.values())


def _combine(prior,updates):
    fields = deepcopy(prior)
    if 'place' in updates and 'place' in fields and fields['place']!=updates['place']:
        fields = {}
    pollutants = set(fields.get('pollutants',()))
    for key,value in updates.items():
        if key.startswith('want_'):
            pollutants.add(key[5:])
        elif value=='baseline':
            fields.pop(key,None)
        elif key!='review':
            fields[key]=value
    if fields.get('schedule_delay_rule')=='individual':
        fields.pop('schedule_delay_months',None)
    if updates.get('schedule_delay_rule')=='uniform' and prior.get('schedule_delay_rule')=='individual':
        for key in list(fields):
            if re.fullmatch(r'site_\d+_delayed',key) and key not in updates:
                fields.pop(key)
    fields['pollutants'] = [pollutant for pollutant in SPECIES if pollutant in pollutants]
    return fields


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    opening = BURNER.search(text) if DELAY_INTENT.search(text) or re.search(r'교체|바꾸|지원',text) and (
        RANKING.search(text) or COUNT_FIRST.search(text) or re.search(r'(?:시비|구비|예산).{0,35}(?:몇\s*기|교체)',text)) else None
    if not (active or opening) or active and not opening and EXIT.search(text):
        return None
    prior = deepcopy(old['fields']) if active else {}
    pending = (old.get('pending_recheck') or {}).get('keys',[]) if active else []
    place,quote,issue = _place(text,regions)
    if issue and not (opening or re.search(r'(?:지역|시군구)\s*(?:은|을|:)',text)):
        issue = None
    state = deepcopy(old or new_state())
    message_list = [*state['messages'][-38:],dict(role='user',content=text)]

    def reply(result,prompt,keys):
        state.update(route=KIND,messages=message_list,revision=state['revision']+1)
        state.pop('view_request',None)
        choices = [UNIFORM,INDIVIDUAL] if keys==['schedule_delay_rule'] else []
        state['clarification'] = dict(prompt=prompt,choices=choices,reason='공장별 교체 수량과 효과 기간의 범위를 확인합니다.') if prompt else None
        state.pop('pending_recheck',None)
        if keys:
            state['pending_recheck'] = dict(keys=keys,prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(result['summary'] if result else None,prompt)))))
        return state

    try:
        if issue:
            raise ValueError(str(issue))
        rows = _rows(text,prior,pending,place,quote,opening)
        if not rows:
            return None
        updates = {row['key']:row['value'] for row in rows}
        fields = _combine(prior,updates)
        if updates.get('mode')=='delay' and prior.get('mode')!='delay':
            fields.pop('schedule_from_allocation',None)
            previous_result = old.get('result') or {}
            if active and prior.get('place')==fields.get('place') and previous_result.get('kind')==KIND:
                if allocation:=previous_result['document']['work'].get('allocation'):
                    fields['schedule_from_allocation'] = dict(revision=result_revision(old),allocation=deepcopy(allocation))
        question = (str(old.get('question',''))+'\n추가 조건: '+text if active else text)[-4000:]
        accepted = select(text,rows,'공장 번호, 기준 가동률과 특정 월 변화, 시비 한도와 기당 시비, 배출률 단위를 원문에서 확인하세요.',config) if config else []
        result = build(fields,question)
    except (ValueError,ProviderError) as error:
        state.update(fields=prior,result=old.get('result') if active else None,interpreter='local')
        state['extraction'] = dict(message=text,interpreter='local',applied_fields={})
        if active and old.get('result'):
            state['result_revision'] = result_revision(old)
        if isinstance(error,ProviderError):
            state['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
        return reply(None,'AI가 이번 입력을 확인하지 못했습니다. 공장 이름과 단위를 붙여 다시 알려주세요.' if isinstance(error,ProviderError) else str(error),pending)

    archive_result(state)
    state.update(fields=fields,result=result,question=question,interpreter='compatible_llm' if accepted else 'local')
    state['extraction'] = dict(message=text,interpreter=state['interpreter'],applied_fields=updates)
    if accepted:
        state['extraction'].update(ai_updates=updates,
            proposals=[dict(key=row['label'],value=row['value'],quote=row['quote'],status='accepted',reason='공장·단위 원문 대조') for row in accepted])
    keys,prompt = next_input(fields,result['document']['work'])
    return reply(result,prompt,keys)
