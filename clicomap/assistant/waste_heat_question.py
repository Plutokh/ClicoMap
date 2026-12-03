"""Resolve waste-heat input roles without replacing user-supplied dated meter rows."""

from copy import deepcopy
import re

from clicomap.planning.waste_heat import ANNUAL, BAEMI, DATES, INPUTS, KIND, OPEN, SURPLUS, USABLE, WEEK, missing, parse_day
from clicomap.reporting.waste_heat import build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, number_value, positive_species
from .provider import ProviderError
from .region_intake import city_label, resolve
from .source_selection import select


HEAT = re.compile(r'소각(?:장|시설|로)?\s*(?:의\s*)?(?:폐열|여열|소각열)|(?:자원회수시설|생활자원처리장).{0,14}(?:폐열|여열)|폐열\s*(?:회수|연계|공급)')
POOL = re.compile(r'(?:배미)?\s*수영장')
RESET = re.compile(r'처음부터|새\s*질문|다른\s*정책')
LEDGER = re.compile(r'같은\s*날.{0,22}(?:자료|기록|비교)|(?:열수요|사용량|열생산량).{0,26}(?:계측|계량|원장|같은\s*날)|일별\s*(?:계측|계량|실측|실적)')
SALES = re.compile(r'(?:판매\s*(?:수입|수익)|팔아\s*들어오는\s*돈|열\s*매출|공급자\s*수입).{0,45}(?:연료비|소비|나눠|분리|비교)|연료비.{0,35}(?:판매\s*수입|열\s*매출)')
INVEST = re.compile(r'투자\s*(?:판단|비교|비용|타당성|회수)|손실률.{0,22}(?:늘면|오르면|바뀌면|→|에서)|사업성')
OPERATE = re.compile(r'(?:보일러|폐열|열수요|운영비).{0,48}(?:어느\s*쪽|유리|저렴|절약되)|운영비(?:를|가|는)?\s*(?:비교|차이)')
HEAT_ONLY = re.compile(r'(?:비용.{0,10}(?:빼고|제외)|(?:대체\s*)?열량만|LNG\s*절감량만)')
POLLUTANT = re.compile(r'NOx|SO[₂2x]|PM[- ]?2\.5|CO[₂2]|질소산화물|황산화물',re.I)
DATE = r'(?:20\d{2}-\d{1,2}-\d{1,2}|20\d{2}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)'
RANGE = re.compile(rf'({DATE})\s*(?:[~∼–]|→|부터|에서)\s*({DATE})')
SEP = r'\s*(?:은|는|을|를|가|이|:|=)?\s*'
NUMBER_PART = r'(?:[\d영공일이삼사오육칠팔구십백천만억조]|(?<=\d)[.,](?=\d))+'
NUMBER = '-?'+NUMBER_PART
MONEY = rf'{NUMBER}(?:[ \t]+{NUMBER_PART})*'
HEAT_UNIT = r'MWh(?![A-Za-z\d]|\s*/)'
OBS = {'supply':r'(?:소각장\s*)?(?:공급\s*가능\s*(?:폐열|열)|가용\s*폐열)',
       'demand':r'수영장\s*(?:유효\s*)?열\s*수요'}
OBSERVATION = re.compile(
    rf'({DATE})(?=\s|[:：,]).{{0,120}}?(?:'
    + '|'.join(rf'{pattern}{SEP}{NUMBER}\s*{HEAT_UNIT}' for pattern in OBS.values())+')',re.I)
RULES = {
    'daily_supply':r'(?:하루|일일|일\s*평균)\s*(?:열원\s*)?(?:공급\s*가능\s*폐열|가용\s*폐열)|(?:하루|일일)\s*가용(?:\s*열량)?',
    'open_demand':r'(?:개관|운영|영업)(?:일|하는\s*날)(?:\s*하루|\s*평균)?\s*(?:수영장\s*)?(?:유효\s*)?열\s*수요',
    'closed_demand':r'(?:휴관|비운영|쉬는)(?:일|\s*날)?(?:\s*하루|\s*평균)?\s*(?:유지\s*)?(?:수영장\s*)?열\s*수요',
    'loss':r'(?:기준\s*)?(?:(?:열\s*)?배관\s*)?열?\s*손실률',
    'alt_loss':r'(?:비교|대안|변경\s*후)\s*(?:(?:열\s*)?배관\s*)?열?\s*손실률',
    'efficiency':r'(?:기존\s*)?(?:LNG\s*|가스\s*)?보일러\s*(?:열)?효율',
    'gas_price':r'(?:LNG|도시가스|가스)(?:\s*연료)?\s*(?:사용)?단가',
    'heat_price':r'(?:수요처\s*)?(?:인도\s*열|폐열|열)\s*(?:의\s*)?(?:판매\s*)?단가',
    'fixed_cost':r'(?:평가\s*기간\s*)?(?:연계\s*)?고정\s*운영비',
    'variable_cost':r'(?:인도\s*열\s*당\s*)?변동\s*운영비',
    'opportunity_cost':r'(?:열원\s*)?(?:송출\s*당\s*)?기회비용',
    'capital':r'(?:폐열\s*연계\s*)?(?:초기\s*투자비|초기\s*설치비|시설\s*투자비)',
    'life':r'(?:설비\s*)?(?:평가\s*수명|경제\s*수명|수명)',
    'discount':r'(?:실질\s*)?할인율',
    'nox':r'(?:기존\s*LNG\s*)?NOx\s*배출계수',
    'sox':r'(?:기존\s*LNG\s*)?(?:SOx|SO₂|SO2)\s*배출계수',
    'pm25':r'(?:기존\s*LNG\s*)?PM[- ]?2\.5\s*배출계수',
    'co2':r'(?:기존\s*LNG\s*)?CO[₂2]\s*배출계수',
}
UNITS = {'MWh/일':r'MWh(?:\s*/\s*일)?', '%':r'(?:%|퍼센트)', '원/MWh':r'원\s*/\s*(?P<heat_unit>MWh|kWh)',
         '원':r'원','년':r'년','kg/MWh':r'(?P<mass_unit>kg\s*/\s*MWh|g\s*/\s*(?:MWh|kWh))'}
COMPARISON = re.compile(rf'{RULES["loss"]}{SEP}(?P<before>{NUMBER})\s*(?:%|퍼센트)\s*(?:에서|→)\s*(?P<after>{NUMBER})\s*(?:%|퍼센트)',re.I)
CHOICES = {OPEN:('closed_weekdays',[]), BAEMI:('closed_weekdays',[0]), USABLE:('usable',True),
           SURPLUS:('surplus',True), ANNUAL:('repeat_annual',True)}
FLAGS = (
    ('usable',True,re.compile(r'(?:온도.{0,12}시간|시간.{0,12}온도).{0,26}(?:조건을?\s*충족|맞는\s*열|모두\s*맞|충분히\s*맞)'),'수요 시간·온도 적합'),
    ('usable',False,re.compile(r'(?:온도|시간).{0,15}(?:조건을?\s*못\s*맞|안\s*맞|맞지\s*않|부족)'),'수요 시간·온도 불일치'),
    ('surplus',True,re.compile(r'발전.{0,15}판매.{0,25}(?:포기\s*없는|줄이지\s*않|차감하지\s*않|그대로).{0,16}잉여열'),'기존 용도에 영향 없는 잉여열'),
    ('repeat_annual',True,re.compile(r'매년\s*(?:이|같은)\s*(?:기간|여름).{0,32}(?:나머지|다른)\s*기간.{0,14}(?:편익\s*)?(?:0|없)'),'매년 같은 계절 운영, 나머지 기간 가정'),
)
WEEKDAY = re.compile(r'(?:매주\s*|정기휴관(?:은|일은)?\s*)?((?:[월화수목금토일]요일)(?:\s*[·,/와과]\s*[월화수목금토일]요일)*)\s*(?:만\s*)?(?:에\s*)?(?:은\s*|는\s*)?(?:휴관|휴장|쉬|닫)',re.I)
NO_HOLIDAYS = re.compile(r'(?:정기휴관|정기\s*휴장)(?:이|일은|은)?\s*(?:없|없이)|매일\s*개관')
ADDITIONAL_OFF = re.compile(rf'((?:{DATE})(?:\s*[,·/]\s*{DATE})*)\s*(?:도\s*)?(?:추가\s*)?(?:휴관|휴장)')
SCENARIO = re.compile(r'계측.{0,10}대신\s*대표값|날짜별\s*자료를?\s*빼고|대표\s*(?:값|일정)(?:으로|을)\s*(?:다시|전환|비교)')


def _date(raw):
    year,month,day = map(int,re.findall(r'\d+',raw))
    return parse_day(f'{year:04d}-{month:02d}-{day:02d}').isoformat()


def _supported_place(text,regions):
    if not regions:
        return None,None
    code,issue = resolve(text,regions)
    city = city_label(text,regions) if not code else None
    if code:
        return dict(code=code,name=next(row['name'] for row in regions if row['code']==code)),None
    return (dict(name=city[0],whole=True),None) if city else (None,issue)


def _observations(text):
    dates = list(re.finditer(DATE,text))
    days = {}
    for index,match in enumerate(dates):
        segment = text[match.end():dates[index+1].start() if index+1<len(dates) else len(text)]
        if not re.match(r'^\s*[:：,]?\s*(?:실측\s*|계량\s*|기록\s*)?(?:소각장\s*|수영장\s*|공급\s*가능|가용\s*폐열)',segment):
            continue
        for key,pattern in OBS.items():
            for found in re.finditer(rf'{pattern}{SEP}({NUMBER})\s*{HEAT_UNIT}',segment,re.I):
                if re.match(NEG,segment[found.end():]):
                    continue
                date_key = _date(match[0])
                day = days.setdefault(date_key,{})
                value = number_value(found[1])
                if key in day and day[key]!=value:
                    raise ValueError('같은 날짜의 같은 열량에 서로 다른 값이 있습니다. 적용할 계량값 하나를 알려주세요.')
                day[key]=value
    if len(days)>366:
        raise ValueError('한 번에 366일 이내의 계측자료를 비교할 수 있습니다.')
    return days


def _fields(text,prior,pending,place):
    candidates = {}

    def add(key,value,quote,label=None):
        if key in candidates and candidates[key]['value']!=value:
            raise ValueError(f'{label or INPUTS[key][0]}에 적용할 값 하나를 알려주세요.')
        candidates[key] = dict(key=key,value=value,quote=quote,label=label or INPUTS[key][0])

    if place:
        short = place['name'].split()[-1]
        add('place',place,short if short in text else text,'열원·수요처 지역')
    if match:=RANGE.search(text):
        if not re.match(NEG,text[match.end():]):
            add('start',_date(match[1]),match[0],'평가 시작일')
            add('end',_date(match[2]),match[0],'평가 종료일')
    for key,label in (('start','시작일'),('end','종료일')):
        if match:=re.search(rf'(?:평가\s*)?{label}{SEP}({DATE})',text):
            if not re.match(NEG,text[match.end():]):
                add(key,_date(match[1]),match[0],label)
        elif pending==[key] and (match:=re.fullmatch(rf'({DATE})(?:입니다|이에요|요)?[.!]?',text)):
            add(key,_date(match[1]),match[0],label)
    comparison = COMPARISON.search(text)
    if comparison and not re.match(NEG,text[comparison.end():]):
        for key,group in (('loss','before'),('alt_loss','after')):
            add(key,number_value(comparison[group]),comparison[0])
    for key,pattern in RULES.items():
        _,unit,_,_ = INPUTS[key]
        raw = MONEY if unit.startswith('원') else NUMBER
        value = rf'(?P<value>{raw})\s*{UNITS[unit]}(?![A-Za-z]|\s*/)'
        matches = list(re.finditer(rf'(?:{pattern}){SEP}{value}',text,re.I))
        if not matches and pending==[key] and (bare:=re.fullmatch(rf'{value}(?:입니다|이에요|요)?[.!]?',text,re.I)):
            matches = [bare]
        for match in matches:
            if (key=='loss' and any(match.start()>=other.start() and match.end()<=other.end()
                                    for other in re.finditer(rf'{RULES["alt_loss"]}{SEP}{value}',text,re.I))) or re.match(NEG,text[match.end():]):
                continue
            if re.match(r'\s*(?:~|∼|–|부터|이상|이하|미만|초과)',text[match.end():]):
                raise ValueError(INPUTS[key][0]+'의 적용값 하나를 알려주세요.')
            quantity = number_value(match['value'])
            if (heat_unit:=match.groupdict().get('heat_unit')) and heat_unit.lower()=='kwh':
                quantity *= 1000
            if (mass_unit:=match.groupdict().get('mass_unit')) and re.sub(r'\s','',mass_unit).lower()=='g/mwh':
                quantity /= 1000
            add(key,int(quantity) if quantity.is_integer() else quantity,match[0])
    for choice,(key,value) in CHOICES.items():
        if not re.search(rf'(?:^|[.\n]\s*){re.escape(choice)}(?=[.\n]|$)',text):
            continue
        add(key,value,choice,choice)
        if choice in (OPEN,BAEMI):
            current_place = (place or prior.get('place') or {}).get('name')
            if choice==BAEMI and current_place!='충청남도 아산시':
                raise ValueError('이 정기휴관 참고 일정은 아산 배미수영장에만 적용할 수 있습니다.')
            add('schedule_reference',choice==BAEMI,choice,'정기휴관 일정의 출처')
    if match:=WEEKDAY.search(text):
        add('closed_weekdays',[WEEK.index(day) for day in dict.fromkeys(re.findall(r'[월화수목금토일]요일',match[1]))],match[0],'정기휴관 요일')
        add('schedule_reference',False,match[0],'사용자 지정 일정')
    elif match:=NO_HOLIDAYS.search(text):
        add('closed_weekdays',[],match[0],'정기휴관 없음')
        add('schedule_reference',False,match[0],'사용자 지정 일정')
    if match:=ADDITIONAL_OFF.search(text):
        add('dates_off',sorted({_date(raw) for raw in re.findall(DATE,match[1])}),match[0],'추가 휴관 날짜')
    for key,value,pattern,label in FLAGS:
        if (match:=pattern.search(text)) and not re.match(NEG,text[match.end():]):
            add(key,value,match[0],label)
    if rows:=_observations(text):
        add('observations',rows,text,'사용자 입력 날짜별 계량 원장')
    if match:=SCENARIO.search(text):
        add('observations',{},match[0],'대표 일정으로 전환')
    pollutants = positive_species(text)
    relevant = [key for key,label in (('nox','NOx'),('sox','SOx'),('pm25','PM2.5')) if label in pollutants]
    if re.search(r'CO[₂2]|이산화탄소',text,re.I):
        relevant.append('co2')
    if relevant and (changed:=list(dict.fromkeys([*prior.get('requested_pollutants',[]),*relevant])))!=prior.get('requested_pollutants'):
        add('requested_pollutants',changed,text,'비교할 직접 배출물질')
    return candidates


def _merge(previous,changes):
    before = previous.copy()
    if 'place' in changes and before.get('place') not in (None,changes['place']):
        before = {}
    if 'observations' in changes and changes['observations']:
        observed = deepcopy(before.get('observations',{}))
        for day,values in changes['observations'].items():
            observed.setdefault(day,{}).update(values)
        changes['observations'] = observed
    if 'dates_off' in changes:
        changes['dates_off'] = sorted(set(changes['dates_off'])|set(before.get('dates_off',())))
    if changes.get('opportunity_cost',0)>0 and 'surplus' not in changes:
        before.pop('surplus',None)
    if changes.get('surplus') and 'opportunity_cost' not in changes:
        before.pop('opportunity_cost',None)
    before.update(changes)
    return before


def try_respond(previous,text,regions,*,config=None):
    from .conversation import new_state

    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    opening = HEAT.search(text) if POOL.search(text) else None
    if not (opening or active):
        return None
    known = deepcopy(old['fields']) if active else {}
    pending = list((old.get('pending_recheck') or {}).get('keys',())) if active else []
    ledger,sales,investment,operating = (pattern.search(text) for pattern in (LEDGER,SALES,INVEST,OPERATE))
    location = text[:opening.start()] if opening else (text if re.fullmatch(r'[가-힣 ]{2,24}(?:입니다|이에요)?[.!?]?',text) else '')
    place,issue = _supported_place(location,regions) if location else (None,None)
    if (active and not opening and re.search(r'경유버스|도로\s*청소|육상전력|운행\s*제한',text)):
        return None
    if not (opening or place or issue or ledger or sales or investment or operating or HEAT_ONLY.search(text) or
            POLLUTANT.search(text) or WEEKDAY.search(text) or
            any(choice in text for choice in CHOICES) or any(pattern.search(text) for _,_,pattern,_ in FLAGS)
            or RANGE.search(text) or OBSERVATION.search(text) or ADDITIONAL_OFF.search(text) or SCENARIO.search(text)
            or re.search(r'시작일|종료일|정기휴관',text) or any(re.search(pattern,text,re.I) for pattern in RULES.values())
            or len(pending)==1 and re.match(NUMBER,text)):
        return None
    saved = deepcopy(old or new_state())
    archive_result(saved)
    state = new_state()
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state.update(route=KIND,fields=known,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,keys,prompt,choices):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='같은 날짜의 공급 열과 수요 열, 비용이 발생하는 주체를 확인합니다.')
            if keys:
                state['pending_recheck'] = dict(keys=keys,prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        return reply('이미 확인한 조건은 유지했습니다.' if active else '',pending,prompt,
                     (old.get('clarification') or {}).get('choices',()) if active else ())

    if issue:
        return hold(str(issue))
    try:
        candidates = _fields(text,known,pending,place)
        heat_only = HEAT_ONLY.search(text)
        signal = ledger or sales or investment or heat_only or operating or opening
        focus = ('ledger' if ledger else 'finance' if sales else 'investment' if investment else
                 'heat' if heat_only else 'operating' if operating else known.get('focus','heat'))
        if signal and (not active or focus!=known.get('focus')):
            candidates['focus'] = dict(key='focus',value=focus,quote=signal[0],label='검토 목적')
        if not candidates:
            return hold('이어서 바꿀 조건과 값을 알려주세요.')
        changes = {key:row['value'] for key,row in candidates.items()}
        proposed = {'focus':focus,**_merge(known,changes.copy())}
        accepted = (select(text,list(candidates.values()),
                           '정기휴관, 일별 열원·수요, 배관 손실률과 비용의 당사자·계량 단위를 원문과 대조하세요.',
                           config) if config and text not in CHOICES else [])
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.')
    except ValueError as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if accepted:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
                                   proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 항목·단위 확인')
                                              for row in accepted])
    return reply(result['summary'],*missing(proposed,result['document']['work']))
