"""Interpret shore-power comparisons without treating timetables as utilization."""

from copy import deepcopy
import re

from clicomap.reporting.shore_seasonal import CONFIRM_METER, INTEGER, MODE_KEYS, SEASONAL_PRICES, SEASONS, SPECS, build, missing

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .input_dependencies import merge_inputs
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, LAND, PORT, RESET, TAIL
from .source_selection import select


ROUTE = 'shore_berth'
FERRY = r'(?:국제\s*)?(?:여객선|카페리)|국제\s*여객\s*(?:부두|터미널)'
SEASON = re.compile(r'(?P<rest>겨울\s*(?:외\s*(?:기간)?|제외)|비\s*겨울(?:\s*기간)?|나머지\s*(?:계절|기간)|'
                    r'기타\s*기간|그\s*외\s*기간)|(?P<winter>겨울(?:철)?)|(?P<other>여름(?:철)?|봄철|가을(?:철)?)')
ENERGY = r'(?:[kMG]Wh)(?![A-Za-z/])'
POWER = r'kW(?![A-Za-z/])'
TIME = r'시간(?!\s*(?:/\s*월|/\s*회|씩))'
UNIT_RATE = r'원\s*/\s*kWh(?![A-Za-z/])'
POWER_TARIFF = r'(?:육상\s*)?(?:전기|전력)\s*(?:량\s*)?(?:단가|요금)'
COMMON_TARIFF = rf'(?:계절\s*)?(?:같은|동일한|공통|단일)\s*{POWER_TARIFF}'
BILL_INTENT = re.compile(rf'{POWER_TARIFF}.{{0,20}}(?:비교|계산|보여|알려|얼마)|'
                         rf'(?:비교|계산).{{0,14}}{POWER_TARIFF}',re.I)
NOX_RESULT = re.compile(r'(?:NOx|질소\s*산화물).{0,22}(?:결과|비교|보여)|(?:비교|보여).{0,15}(?:NOx|질소\s*산화물)',re.I)
ONE_SEASON_VALUE = re.compile(rf'(?P<season>여름(?:철)?|봄철|가을(?:철)?)(?:(?!겨울|나머지\s*기간|[.!?]).){{0,35}}'
                              rf'{NUM}\s*(?:{ENERGY}|{UNIT_RATE}|회|번|시간)',re.I)
INTAKE_SUFFIX = r'\s*(?:가|이|은|는)?\s*(?:아니고|아닙니다|아니에요|인지|일까요|인가요|였나요|될까요)'
UNIT_FACTOR = r'(?:g\s*/\s*kWh|kg\s*/\s*MWh)(?![A-Za-z/])'
COEF = {
    'ship_factor':(r'선내\s*전기\s*생산\s*(?:기준\s*)?NOx\s*(?:배출\s*)?계수',NUM,UNIT_FACTOR),
    'grid_factor':(r'소비단\s*전력\s*NOx\s*(?:배출\s*)?계수',NUM,UNIT_FACTOR),
}
ACTIVITY = {
    'kwh': (r'(?:(?:육상\s*전력|사용|공급)\s*){1,2}(?:전력량|량)',NUM,ENERGY),
    'calls':(r'(?:실제\s*)?(?:육상\s*전력\s*)?(?:이용|접속|사용)\s*(?:접안\s*)?(?:횟수|건수)',NUM,r'회'),
    'total_hours':(r'(?:(?:총|합산|누적)\s*(?:실제\s*)?접속\s*시간|접속\s*시간\s*(?:총합|합계))',NUM,TIME),
    'hours':(r'(?:회당\s*|평균\s*)?(?:실제\s*)?접속\s*시간',NUM,TIME),
    'load':(r'(?:접속\s*시간\s*가중\s*)?(?:접속\s*중\s*)?(?:평균\s*)?전기\s*부하',NUM,POWER),
}
REVERSED_CALLS = re.compile(rf'(?P<v>{NUM})\s*(?P<u>회|번)\s*(?:이용|접속|연결|사용)(?!\s*(?:하지|하지는))',re.I)
MEASURED_TOTAL = re.compile(rf'실제(?:로)?\s*(?:(?:전력(?:을)?|육상전력(?:을)?)\s*)?연결한\s*시간{ATTACH}'
                             rf'(?:합쳐서|합산(?:해서)?|총)\s*(?P<v>{NUM})\s*(?P<u>{TIME})',re.I)
SEASON_RATE = re.compile(rf'^\s*(?:에(?:는)?|엔)?\s*(?:(?:{POWER_TARIFF}|요금|단가){ATTACH})?'
                         rf'{ATTACH}(?P<v>{NUM})\s*(?P<u>{UNIT_RATE})',re.I)
THRESHOLD = {
    'price_before':(r'(?:기준|기존)\s*(?:육상\s*)?(?:전기|전력)\s*(?:량\s*)?(?:단가|요금)',MONEY_NUM,UNIT_RATE),
    'price_after':(r'(?:(?:변경(?:\s*후)?|새)\s*)?(?:육상\s*)?(?:전기|전력)\s*(?:량\s*)?(?:단가|요금)',MONEY_NUM,UNIT_RATE),
    'avoid_price':(r'선내\s*발전\s*(?:회피\s*)?(?:단가|비용)',MONEY_NUM,UNIT_RATE),
    'fixed':(r'연간\s*(?:추가\s*)?고정\s*(?:운영\s*)?비',MONEY_NUM,r'원(?:\s*/\s*년)?(?!\s*/)'),
    'load':ACTIVITY['load'],
    'available':(r'연간\s*(?:육상\s*전력\s*)?접속\s*가능\s*시간',NUM,TIME),
}
RECONCILE = {
    'meter_kwh':(r'(?:접속|계량)\s*원장(?:의)?\s*(?:전력량\s*)?(?:합계)?',NUM,ENERGY),
    'billed_kwh':(r'(?:전력량\s*)?(?:전기|전력)?\s*청구서(?:의)?\s*(?:전력량\s*)?(?:합계)?',NUM,ENERGY),
}
EQUIPMENT = {
    'quantity':(r'(?:중복을\s*뺀\s*)?(?:신규|고유|설치\s*대상)\s*장비\s*(?:수|대수|수량)?',NUM,r'대'),
    'asset_price':(r'장비\s*(?:대)?당\s*(?:초기\s*)?(?:투자\s*비|설치\s*비|단가)',MONEY_NUM,r'원(?:\s*/\s*대)?(?!\s*/)'),
    'annual_calls':(r'연간\s*'+ACTIVITY['calls'][0],NUM,r'회'),
}
TWO_PRICES = re.compile(
    rf'(?:육상\s*)?(?:전기|전력)\s*(?:변동\s*)?(?:요금|단가){ATTACH}'
    rf'(?P<old>{MONEY_NUM})\s*원(?:\s*/\s*kWh)?\s*(?:에서|→|->)\s*(?P<new>{MONEY_NUM})\s*{UNIT_RATE}',re.I)
METER = re.compile(r'(?:같은|동일한|동일)\s*계량기(?:의?|와|과|·|,|\s|에서|이고|이며)+'
                   r'(?:같은\s*|동일한?\s*)?(?:검침\s*기간|검침\s*시작[·\s]+종료)')
COUNT_BASIS = re.compile(r'선박\s*수보다\s*(?:육상\s*전력\s*)?이용\s*횟수|(?:육상\s*전력\s*)?이용\s*횟수\s*(?:를|로)?\s*(?:적용|사용|기준)')
YEAR = re.compile(r'(?<!\d)(19\d{2}|20\d{2}|21\d{2})\s*년')
YEAR_CONTEXT = re.compile(r'평가\s*(?:기준\s*)?연도|^\s*(?:그럼\s*)?(?:19|20|21)\d{2}\s*년'
                          r'\s*(?:입니다|이에요|이요|요|으?로\s*(?:바꿔|변경|수정)(?:해)?(?:\s*줘|주세요)?)?[.!?]?\s*$')
COUNT_UNITS = {'kwh':1,'mwh':1000,'gwh':1_000_000}
TABLES = {'threshold':THRESHOLD,'reconcile':RECONCILE,'equipment':EQUIPMENT,'seasonal':COEF}
UNRELATED = r'보일러|소각장|경유\s*버스|방풍망|하역\s*장비|염화칼슘'


def _intent(text):
    if (re.search(r'육상\s*(?:전력|전원)|전기\s*요금|전력\s*단가',text)
            and re.search(r'접속\s*시간|운전\s*시간',text)
            and re.search(r'손익|뒤집|같아지|역전|본전|회수',text)):
        return 'threshold'
    if re.search(r'(?:접안|접속)\s*(?:원장|기록)',text) and re.search(r'청구서|검침',text):
        return 'reconcile'
    if re.search(r'장비\s*(?:초기\s*)?(?:투자비|설치비)',text) and re.search(r'반복|여러\s*번|한\s*번|중복',text):
        return 'equipment'
    if re.search(r'겨울',text) and re.search(r'연중|연간|1\s*년\s*내내|12\s*개월',text) and re.search(LAND,text,re.I):
        return 'seasonal'
    return None


def _candidates(text,mode,opening,place,pending):
    result = {}

    def put(key,value,quote,label=None):
        if key in result and result[key]['value']!=value:
            raise ValueError((label or SPECS[key][0])+'에 적용할 값을 하나로 알려주세요.')
        result[key] = dict(key=key,value=value,quote=quote,label=label or SPECS[key][0])

    def number(key,raw,unit,quote):
        value = number_value(raw)
        if key.endswith('_kwh'):
            value *= COUNT_UNITS[unit.lower()]
        if key in INTEGER and value.is_integer():
            value = int(value)
        put(key,value,quote)

    def accepted(tail):
        return not (re.match(NEG,tail) or re.match(INTAKE_SUFFIX,tail))

    def read(patterns,segment,prefix='',evidence=''):
        for key,(label,num,unit) in patterns.items():
            for match in re.finditer(rf'(?:{label}){ATTACH}(?P<v>{num})\s*(?P<u>{unit})',segment,re.I):
                tail = segment[match.end():]
                if not accepted(tail):
                    continue
                if key=='price_after' and TWO_PRICES.search(segment):
                    continue
                if key=='price_after' and re.search(r'(?:기준|기존)\s*$',segment[:match.start()]):
                    continue
                if key=='hours' and not re.match(r'회당|평균',match[0]):
                    if prefix+'total_hours' in result:
                        continue
                    raise ValueError('접속시간이 회당 평균인지 계절 전체의 합산인지 알려주세요.')
                if key=='load' and re.search(r'정격(?:\s*최대)?\s*$',segment[:match.start()]):
                    raise ValueError('정격출력과 접속 중 평균 전기부하는 다릅니다. 평균 전기부하를 입력해 주세요.')
                if re.match(TAIL,tail):
                    raise ValueError(SPECS[prefix+key][0]+'을 하나의 값으로 알려주세요.')
                quote = evidence+segment[:match.end()] if evidence else match[0]
                number(prefix+key,match['v'],match['u'],quote)

    if opening:
        put('intent',mode,text,'검토 목적')
    if place:
        name,quote = place
        put('region',name,quote,'대상 지역')
    if mode=='threshold' and (rates:=TWO_PRICES.search(text)):
        number('price_before',rates['old'],'원/kWh',rates[0])
        number('price_after',rates['new'],'원/kWh',rates[0])
    read(TABLES[mode],text)
    if mode=='seasonal':
        years = {int(match[1]):match[0] for match in YEAR.finditer(text)
                 if not re.match(NEG,text[match.end():])}
        if len(years)>1:
            raise ValueError('겨울과 그 외 기간은 같은 기준연도에 맞춰 주세요. 두 연도의 전력량을 하나의 연중 합계로 묶지 않습니다.')
        if years and (opening or SEASON.search(text) or YEAR_CONTEXT.search(text)):
            year,quote = next(iter(years.items()))
            put('evaluation_year',year,quote)
        matches = list(SEASON.finditer(text))
        nonseasonal = not matches
        common_label = rf'{COMMON_TARIFF}|{POWER_TARIFF}|^\s*(?:요금|단가)' if nonseasonal else COMMON_TARIFF
        read({'seasonal_rate':(common_label,NUM,UNIT_RATE)},text)
        for index, match in enumerate(matches):
            if match.lastgroup=='other':
                continue
            end = matches[index+1].start() if index+1<len(matches) else len(text)
            segment = text[match.end():end]
            season = match.lastgroup+'_'
            for key,pattern in (('calls',REVERSED_CALLS),('total_hours',MEASURED_TOTAL),('rate',SEASON_RATE)):
                if (stated:=pattern.search(segment)) and accepted(segment[stated.end():]):
                    if re.match(TAIL,segment[stated.end():]):
                        raise ValueError(SPECS[season+key][0]+'을 하나의 값으로 알려주세요.')
                    number(season+key,stated['v'],stated['u'],match[0]+segment[:stated.end()])
            read(ACTIVITY,segment,season,match[0])
            if bare:=re.match(rf'{ATTACH}(?P<v>{NUM})\s*(?P<u>{ENERGY})',segment,re.I):
                tail = segment[bare.end():]
                if not re.match(NEG,tail):
                    if re.match(TAIL,tail):
                        raise ValueError(SPECS[season+'kwh'][0]+'을 하나의 값으로 알려주세요.')
                    number(season+'kwh',bare['v'],bare['u'],match[0]+bare[0])
        if count:=COUNT_BASIS.search(text):
            put('uses_calls',True,count[0],'고유 선박 수와 이용 횟수 구분')
        if nox:=next((match for match in re.finditer(r'NOx|질소\s*산화물',text,re.I)
                       if not re.match(NEG,text[match.end():])),None):
            put('want_nox',True,nox[0],'순NOx 비교 요청')
        price = next((result[key] for key in SEASONAL_PRICES if key in result),None)
        bill = BILL_INTENT.search(text)
        if price or bill:
            quote = price['quote'] if price else bill[0]
            put('want_bill',True,quote,'계절별 전력량 요금 검토')
            put('focus','bill',quote,'첫 화면에 전력량 요금 표시')
        elif nox_screen:=NOX_RESULT.search(text):
            put('focus','nox',nox_screen[0],'첫 화면에 NOx 감축 표시')
    if mode=='reconcile':
        if same:=METER.search(text):
            tail = text[same.end():]
            negative = re.match(NEG,tail) or re.match(r'\s*(?:이|은|과)?\s*(?:아니|아닙|다르|다릅|달라)',tail)
            uncertain = re.match(r'\s*(?:이|가|은|을)?\s*(?:인지|일까요|인가요|\?)',tail)
            if negative or uncertain:
                put('same_meter',False,same[0],'계량기와 검침기간 미확인')
            elif re.match(r'\s*(?:입니|이예|이에|이 맞|은 같| 기준| 기준으로|으로|[,.;]|$)',tail):
                put('same_meter',True,same[0],'계량기와 검침기간 일치')
        elif re.search(r'(?:계량기|검침\s*기간)(?:가|이|는|은)?\s*(?:다르|다릅|달라)',text):
            put('same_meter',False,text,'계량기와 검침기간 불일치')
        elif list(pending)==['same_meter'] and re.fullmatch(
            r'(?:네[,.]?\s*)?(?:둘\s*다|두\s*가지\s*모두)\s*(?:같습니다|같아요|맞습니다|맞아요|동일합니다)[.!]?',text):
            put('same_meter',True,text,'현재 확인 중인 두 범위가 일치')
    if len(pending)==1 and (key:=pending[0]) in SPECS and key not in result:
        unit = ENERGY if key.endswith('_kwh') else UNIT_FACTOR if key in COEF else re.escape(SPECS[key][1])
        numeric = MONEY_NUM if SPECS[key][1].startswith('원') else NUM
        if bare:=re.fullmatch(rf'(?P<v>{numeric})\s*(?P<u>{unit})\s*(?:입니다|이에요|예요|이요|요)?[.?!]?',text,re.I):
            number(key,bare['v'],bare['u'],bare[0])
            if key in SEASONAL_PRICES:
                put('want_bill',True,bare[0],'계절별 전력량 요금 검토')
                put('focus','bill',bare[0],'첫 화면에 전력량 요금 표시')
    return list(result.values())


def _merge(fields,updates,mode):
    keep = fields.copy()
    if (fields.get('intent') not in (None,mode) or
            'region' in updates and fields.get('region') not in (None,updates['region'])):
        keep = {key:fields[key] for key in ('region',) if key in fields}
    dependents = {}
    if mode=='seasonal':
        if 'evaluation_year' in updates and keep.get('evaluation_year') not in (None,updates['evaluation_year']):
            for key in MODE_KEYS[mode]:
                keep.pop(key,None)
        if 'seasonal_rate' in updates:
            keep.pop('winter_rate',None)
            keep.pop('rest_rate',None)
        for season in SEASONS:
            for key in ('calls','total_hours','load'):
                dependents[f'{season}_{key}'] = (f'{season}_kwh',)
            dependents[f'{season}_hours'] = (f'{season}_kwh',f'{season}_total_hours')
    if mode=='reconcile':
        dependents.update({key:('same_meter',) for key in RECONCILE if key in keep})
    return merge_inputs(keep,{**updates,'intent':mode},dependents)


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    original = old.get('fields',{})
    active = old.get('route')==ROUTE and original.get('intent') in MODE_KEYS and not RESET.search(text)
    mode = _intent(text)
    opening = bool(mode and (active or re.search(rf'{FERRY}|{LAND}',text,re.I)) and not re.search(UNRELATED,text))
    if not (opening or active and not re.search(UNRELATED,text)):
        return None
    mode = mode if opening else original['intent']
    fields = original if active else {}
    pending = (old.get('pending_recheck') or {}).get('keys',()) if active and mode==fields['intent'] else ()
    code,issue = resolve(text,regions)
    place = None
    if code and (opening or is_region_reply(text,code,regions)):
        place = (next(row['name'] for row in regions if row['code']==code),text)
    elif port:=PORT.search(text):
        place = (port[1],port[0])

    from .conversation import new_state
    saved = deepcopy(old or new_state())
    archive_result(saved)
    state = new_state()
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state.update(route=ROUTE,fields=deepcopy(fields),revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content, keys=(), prompt=''):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=[CONFIRM_METER] if keys==('same_meter',) else [],
                reason='같은 선석·공급 전력·연간 비용으로 비교하고 접안 횟수와 고유 장비를 분리합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=ROUTE)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('',tuple(pending),prompt)

    try:
        candidates = _candidates(text,mode,opening,place,pending)
        if issue and (opening or re.search(r'지역|우리\s*동네|구입니다',text)):
            return hold(str(issue))
        if not candidates:
            if active and mode=='seasonal' and re.search(r'여름.{0,24}(?:회|kWh|시간|kW)',text,re.I):
                return hold('여름 실적에는 봄·가을이 포함되지 않습니다. 연중 비교에는 겨울 외 기간 전체의 전력량이나 이용 조건이 필요합니다.')
            return None
        updates = {row['key']:row['value'] for row in candidates}
        if place and fields.get('region') not in (None,place[0]):
            question = text
            state['question'] = question
        proposed = _merge(fields,updates,mode)
        selected = select(text,candidates,'요청의 계절 범위와 이용 접안, kWh·kW·회당 시간, 가격과 비용 범위를 확인하세요. 월별 대조는 계량기와 검침기간 확인을 구분하세요.',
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
    summary = result['summary']
    if mode=='seasonal':
        if extra:=ONE_SEASON_VALUE.search(text):
            summary += f" {extra['season']}에만 해당하는 값은 겨울 외 기간 전체에 적용하지 않았습니다."
        retained = [label for season,label in SEASONS.items() if season+'_calls' in updates
                    and season+'_total_hours' in fields and season+'_total_hours' not in updates
                    and season+'_total_hours' in proposed]
        if retained:
            summary += ' '+'·'.join(retained)+'의 이용 횟수를 갱신했습니다. 전력량에는 이미 입력한 합산 접속시간을 유지했습니다.'
    return reply(summary,*missing(proposed))
