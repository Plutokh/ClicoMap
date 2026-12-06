"""Bind trial calendar, operating assumptions, and time-matched grid factors."""

import re
from copy import deepcopy
from datetime import date

from clicomap.planning.furnace_trial import EXCLUSIONS, GRID_MODES, INPUTS, KIND, OFF_DAYS, WEEKDAYS, missing
from clicomap.reporting.furnace_trial import build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import NEG, NUM, number_value, positive_species
from .provider import ProviderError
from .region_intake import city_label, is_region_reply, resolve
from .source_selection import select


FURNACE = re.compile(r'전기\s*(?:용해로|가열로|소성로|로)|전기로|전기\s*가열')
TRIAL = re.compile(r'시험|격주|주말')
FACTORS = re.compile(r'전력\s*(?:의\s*)?배출\s*계수|(?:전력|발전).{0,16}(?:시간대|시간별).{0,12}(?:계수|자료)')
GUIDE = re.compile(r'(?:어떤|어느)\s*(?:날짜|달력|시간|자료|계수)|날짜와\s*시간|(?:자료|자료원).{0,12}(?:알려|써야|필요)')
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:정책|공장|설비)')
CALCULATE = re.compile(r'계산해|비교해|가동일|언제|얼마|결과')
WEEKLY = re.compile(r'격주|2\s*주(?:에\s*(?:한|1)\s*번|마다)|매주|매\s*주말|주마다')
WEEKEND = re.compile(r'토\s*(?:요일)?\s*[·ㆍ··,/와과~및 ]+\s*일(?:요일)?(?:\s*모두)?|토요일과\s*일요일|토요일만|일요일만')
YEAR = re.compile(r'(?:(?:평가|비교|시험|가동)\s*(?:연도|기준)\s*)?(20\d{2})\s*년(?!\s*\d+\s*월)')
NEXT = re.compile(r'내년|다음\s*해|이듬해')
DATE = r'(?:20\d{2}-\d{1,2}-\d{1,2}|20\d{2}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)'
ANCHOR = re.compile(rf'(?:격주\s*)?(?:기준\s*(?:시험\s*)?주말(?:\s*날짜)?|첫\s*(?:전기로\s*)?시험일|격주\s*기준일)(?:을|은|는|이|:)?\s*({DATE})')
CLOCK = r'(\d{1,2})\s*:\s*(\d{2})'
WINDOW = re.compile(rf'(?<!\d){CLOCK}\s*(?:[~∼–-]|부터|에서)\s*{CLOCK}(?!\d)')
MONTH_OP = re.compile(r'다시\s*(?:포함|시험|가동)|(?:제외|빼|쉬)(?:고|어|줘|주세요|요|도록|\b)?')
MONTHS = re.compile(r'(?<!\d)(\d{1,2})\s*월?\s*(?:[~∼–-]|부터)\s*(\d{1,2})\s*월|(?<!\d)(\d{1,2})\s*월(?!\s*\d+\s*일)')
MONTH_LIST = re.compile(r'(?<!\d)(\d{1,2}(?:\s*월?\s*[,·ㆍ]\s*\d{1,2})+)\s*월')
SEP = r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
SPEC = r'(?:NOx|SO2|SO₂|PM[- ]?2\.5|PM[- ]?10|CO(?:2|₂)?|질소산화물|이산화황|초미세먼지|일산화탄소|이산화탄소)'
GRID_UNITS = r'(?P<unit>g\s*/\s*kWh|kg\s*/\s*MWh|kg\s*/\s*kWh)'
PROFILE_VALUE = re.compile(rf'(?:(?P<day>{DATE})\s+)?(?<!\d)(?P<h>\d{{1,2}})\s*(?:시|:00){SEP}(?P<num>{NUM})\s*{GRID_UNITS}',re.I)
PROFILE_SCOPE = re.compile(r'(?:소비단|수전단).{0,18}(?:시간대|날짜.{0,8}시간).{0,12}계수|(?:시간대|날짜.{0,8}시간).{0,12}(?:소비단|수전단).{0,7}계수')
PERCENT_REJECT = r'\s*(?:~|∼|–|부터|이상|이하|미만|초과)'
SCOPE_NATURAL = re.compile(r'두\s*안\s*모두\s*(?:쉬|제외|빼)|전기로\s*(?:시험)?\s*만\s*(?:빼|제외)')
OFF_NATURAL = re.compile(r'(?:시험하지\s*않는|시험을\s*안\s*하는|시험(?:이)?\s*없는|쉬는|나머지)\s*날.{0,24}(?:기존\s*연료|미가동|가동하지\s*않)')
DISTRIBUTE = re.compile(r'(?:일\s*)?전력량을?\s*(?:시험시간에|시간대별로|시험\s*시간에|시간별로)?\s*균등\s*(?:배분|분배)|시험\s*시간.{0,12}(?:전력|부하).{0,10}일정.{0,12}가정')
UNEVEN = re.compile(r'(?:전력량|부하|전력|균등\s*배분).{0,24}(?:균등하지\s*않|일정하지\s*않|시간대마다\s*(?:달라|다르)|배분.{0,8}아니)')
RULES = {
    'load_kw':(r'(?:(?:시험|가동)\s*중\s*)?(?:평균\s*)?(?:추가\s*)?소비전력(?:\s*평균)?',r'kW(?!h)'),
    'energy_day':(r'(?:전기로\s*)?(?:가동일당|일일|일당|하루)\s*(?:계량\s*)?(?:추가\s*)?(?:소비\s*)?전력량',r'kWh\s*/\s*(?:일|day|d)'),
    'fuel_direct':(rf'(?:기존\s*연료안?|기준\s*연료안?|연료안)\s*(?:가동일당|일당|하루)?\s*(?:{SPEC}\s*)?(?:굴뚝|직접)\s*(?:{SPEC}\s*)?배출량',r'kg\s*/\s*(?:일|day|d)'),
    'electric_direct':(rf'전기로(?:안)?\s*(?:가동일당|일당|하루)?\s*(?:{SPEC}\s*)?(?:굴뚝|직접)\s*(?:{SPEC}\s*)?배출량',r'kg\s*/\s*(?:일|day|d)'),
    'uniform_factor':(rf'(?:기간\s*공통\s*|연평균\s*|주말\s*평균\s*)?(?:소비단|수전단)\s*(?:{SPEC}\s*)?(?:전력\s*)?배출계수',GRID_UNITS),
}


def _date_text(raw):
    return date(*map(int,re.findall(r'\d+',raw))).isoformat()


def _factor(value,unit):
    return value*(1000 if re.sub(r'\s+','',unit.lower())=='kg/kwh' else 1)


def _month_values(text):
    values = {int(number) for match in MONTH_LIST.finditer(text) for number in re.findall(r'\d+',match[1])}
    for match in MONTHS.finditer(text):
        if match[3]:
            values.add(int(match[3]))
            continue
        start,end = int(match[1]),int(match[2])
        if not 1<=start<=12 or not 1<=end<=12:
            raise ValueError('제외월을 1~12월로 알려주세요.')
        values.update(range(start,end+1) if start<=end else (*range(start,13),*range(1,end+1)))
    return values


def _change_months(text,previous):
    updated = set(previous)
    applied = False
    start = 0
    for action in MONTH_OP.finditer(text):
        before = text[start:action.start()]
        start = action.end()
        if not (values:=_month_values(before)) or re.match(NEG,text[start:]):
            continue
        if action[0].startswith('다시'):
            updated.difference_update(values)
        elif re.search(r'월\s*만',before):
            updated = values
        else:
            updated.update(values)
        applied = True
    if not applied and (explicit:=re.search(r'제외월(?:은|이|:)?\s*(.+)',text)) and (values:=_month_values(explicit[1])):
        updated,applied = values,True
    return sorted(updated) if applied else None


def _inputs(text,prior,pending,place,quote,today):
    found = {}

    def add(key,value,span,label=None):
        if key in found and found[key]['value']!=value:
            raise ValueError((label or INPUTS[key][0])+'의 적용값을 한 가지로 알려주세요.')
        found[key] = dict(key=key,value=value,quote=span,label=label or INPUTS[key][0])

    if place:
        add('place',place,quote,'대상 지역')
    for year in YEAR.finditer(text):
        if not re.match(NEG,text[year.end():]):
            add('year',int(year[1]),year[0])
    if 'year' not in found and (relative:=NEXT.search(text)) and not re.match(NEG,text[relative.end():]):
        year = date.fromisoformat(today).year
        add('year',int(prior.get('year',year) if relative[0]!='내년' else year)+1,relative[0])
    for cycle in WEEKLY.finditer(text):
        if not re.match(NEG,text[cycle.end():]):
            add('interval',2 if re.search(r'격주|2\s*주',cycle[0]) else 1,cycle[0],'전기로 시험 반복 주기')
    if text in WEEKDAYS:
        add('weekdays',WEEKDAYS[text],text,'실제 시험 요일')
    elif (weekends:=WEEKEND.search(text)) and not re.match(NEG,text[weekends.end():]):
        add('weekdays',[5] if '토요일만' in weekends[0] else [6] if '일요일만' in weekends[0] else [5,6],weekends[0],'실제 시험 요일')
    if (anchor:=ANCHOR.search(text)) or ('anchor' in pending and (anchor:=re.fullmatch(rf'({DATE})(?:입니다|이요|요)?[.!]?',text))):
        add('anchor',_date_text(anchor[1]),anchor[0],'격주 기준 시험일')
        add('anchor_start',bool(re.search(r'첫\s*',anchor[0])),anchor[0],'첫 시험일 이전의 격주 적용 여부')
    if (clock:=WINDOW.search(text)) and not re.match(NEG,text[clock.end():]):
        h1,m1,h2,m2 = map(int,clock.groups())
        if h1>23 or h2>24 or m1>59 or m2>59 or h2==24 and m2:
            raise ValueError('시험 시각을 00:00~24:00의 한국시간으로 알려주세요.')
        add('window',[60*h1+m1,60*h2+m2],clock[0],'시험 시작·종료 시각')
    if (changed:=_change_months(text,prior.get('excluded_months',()))) is not None:
        add('excluded_months',sorted(changed),text,'시험에서 빼거나 다시 포함할 달')
    for key,choices in (('exclusion_scope',EXCLUSIONS),('off_action',OFF_DAYS),('grid_mode',GRID_MODES)):
        for label,value in choices.items():
            if choice:=re.search(r'(?:^|(?<=[,.\n]))\s*('+re.escape(label)+r')(?=\s*(?:[,.!\n]|$))',text):
                add(key,value,choice[1],{'exclusion_scope':'제외하는 대안','off_action':'시험 외 가동 방식','grid_mode':'소비단 계수 해상도'}[key])
    exclusion_scope = SCOPE_NATURAL.search(text)
    if exclusion_scope and not re.match(NEG,text[exclusion_scope.end():]):
        add('exclusion_scope','electric' if exclusion_scope[0].startswith('전기로') else 'both',exclusion_scope[0],'제외하는 대안')
    off_scope = OFF_NATURAL.search(text)
    if off_scope and not re.match(NEG,text[off_scope.end():]):
        add('off_action','fuel' if '기존' in off_scope[0] else 'idle',off_scope[0],'시험 외 가동 방식')
    if uneven:=UNEVEN.search(text):
        add('uniform_load',False,uneven[0],'시험시간의 균등 부하 가정 철회')
    elif distribute:=DISTRIBUTE.search(text):
        if not re.match(NEG,text[distribute.end():]):
            add('uniform_load',True,distribute[0],'하루 전력량 균등 부하 가정')
    species = [s for s in positive_species(text) if s in ('NOx','PM2.5','PM10','CO')]
    if re.search(r'(?<![A-Za-z])(?:SO2|SO₂)(?!\d)|이산화황',text,re.I):
        species.append('SO2')
    if re.search(r'(?<![A-Za-z])(?:CO2|CO₂)(?!\d)|이산화탄소',text,re.I):
        species.append('CO2')
    if len(set(species))>1:
        raise ValueError('굴뚝과 전력 계수를 같은 물질로 맞춥니다. 먼저 비교할 물질 하나를 지정해 주세요.')
    if species:
        name = species[0]
        add('species',name,text,'대상 배출물질')
    for key,(prefix,unit) in RULES.items():
        quantity = rf'(?P<value>{NUM})\s*{unit}'
        candidates = list(re.finditer(rf'{prefix}{SEP}{quantity}(?![A-Za-z\d]|\s*/)',text,re.I))
        if not candidates and pending==[key] and (match:=re.fullmatch(rf'{quantity}(?:입니다|요)?[.!]?',text,re.I)):
            candidates = [match]
        for match in candidates:
            if re.match(NEG,text[match.end():]):
                continue
            if re.match(PERCENT_REJECT,text[match.end():]):
                raise ValueError(INPUTS[key][0]+'의 적용값을 하나만 알려주세요.')
            value = number_value(match['value'])
            if key=='uniform_factor':
                value = _factor(value,match['unit'])
                add('grid_mode','uniform',match[0],'기간 전체에 한 가지 소비단 계수 사용')
            add(key,value,match[0])
    supply_boundary = re.search(r'(?:발전단|송전단).{0,28}(?:전력|계수)',text)
    if not supply_boundary and (PROFILE_SCOPE.search(text) or prior.get('grid_mode') in ('hour_profile','dated')):
        groups = {}
        for item in PROFILE_VALUE.finditer(text):
            if re.match(NEG,text[item.end():]):
                continue
            hour = int(item['h'])
            if not 0<=hour<24:
                raise ValueError('전력 계수의 한국시간은 00~23시입니다.')
            mode = 'dated' if item['day'] else 'hour_profile'
            stamp = f"{_date_text(item['day'])} {hour:02d}:00" if item['day'] else str(hour)
            number = _factor(number_value(item['num']),item['unit'])
            if stamp in groups.get(mode,{}) and groups[mode][stamp]!=number:
                raise ValueError('같은 시간대 전력 계수는 한 값만 입력해 주세요.')
            groups.setdefault(mode,{})[stamp] = number
        if groups:
            if len(groups)>1:
                raise ValueError('한 요청에서 날짜·시간 실적과 반복 시간대 대표치는 하나만 지정해 주세요.')
            mode,profile = next(iter(groups.items()))
            add('grid_mode',mode,text,'소비단 계수 해상도')
            add(mode,profile,text,'사용자가 입력한 시간대별 소비단 배출계수')
    return found


def try_respond(previous,text,regions,*,config=None,today=None):
    from .conversation import new_state

    prior_state = previous or {}
    active = prior_state.get('route')==KIND and not RESET.search(text)
    opening = FURNACE.search(text) and TRIAL.search(text)
    if not (opening or active):
        return None
    if active and not opening and re.search(r'버스|보일러|선박\s*육상전력|다른\s*분야',text):
        return None
    prior = deepcopy(prior_state['fields']) if active else {}
    pending = list((prior_state.get('pending_recheck') or {}).get('keys',())) if active else []
    code,issue = resolve(text,regions) if regions else (None,None)
    city = city_label(text,regions) if not code else None
    name = next((r['name'] for r in regions if r['code']==code),None) if code else city[0] if city else None
    place = (dict(name=name,code=code) if code else dict(name=name,whole=True)) if name else None
    location_only = code and is_region_reply(text,code,regions) or city and text.rstrip('.!?') in (city[1],city[1]+'입니다')
    follow = (opening or location_only or issue or FACTORS.search(text) or GUIDE.search(text) or CALCULATE.search(text)
              or any(pattern.search(text) for pattern in (YEAR,NEXT,WEEKLY,WEEKEND,WINDOW,ANCHOR,MONTH_OP,PROFILE_VALUE,SCOPE_NATURAL,OFF_NATURAL,DISTRIBUTE,UNEVEN))
              or text in WEEKDAYS|EXCLUSIONS|OFF_DAYS|GRID_MODES or '균등' in text
              or any(re.search(rule,text,re.I) for rule,_ in RULES.values())
              or len(pending)==1 and re.match(NUM,text) or re.fullmatch(rf'{SPEC}(?:로|입니다|요)?[.!]?',text,re.I)
              or any(label in text for label in WEEKDAYS|EXCLUSIONS|OFF_DAYS|GRID_MODES))
    if not follow:
        return None
    saved = deepcopy(prior_state or new_state())
    archive_result(saved)
    question = ((saved['question']+'\n' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=prior,revision=saved['revision']+1,history=saved['history'],question=question,
                 messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(summary,keys,prompt,choices):
        if prompt:
            state['clarification'] = dict(prompt=prompt,choices=list(choices),reason='달력·굴뚝·전원 계수의 시간 경계를 맞춥니다.')
            state['pending_recheck'] = dict(keys=keys,prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(summary,prompt)))))
        return state

    def hold(prompt,keys=None):
        if active and prior_state.get('result'):
            state.update(result=prior_state['result'],result_revision=result_revision(prior_state))
        choices = (prior_state.get('clarification') or {}).get('choices',()) if keys is None and active else ()
        return reply('기존 입력을 유지했습니다.' if active else '',pending if keys is None else keys,prompt,choices)

    if issue and not city:
        return hold(str(issue),['place'])
    try:
        alias = name.split()[-1] if name else ''
        quote = next((value for value in (name,alias,alias.removesuffix('시').removesuffix('군').removesuffix('구')) if value and value in text),text)
        found = _inputs(text,prior,pending,place,quote,today or date.today().isoformat())
        if (re.search(r'발전단|송전단',text) and FACTORS.search(text) and not GUIDE.search(text)
                and not (set(found)&{'uniform_factor','dated','hour_profile'})):
            return hold('발전단 계수에 송배전 손실을 반영한 소비단 계수를 같은 물질의 g/kWh로 알려주세요.')
        if FACTORS.search(text) and GUIDE.search(text):
            found['guide_only'] = dict(key='guide_only',value=True,quote=FACTORS.search(text)[0],label='전력 배출계수 자료와 매칭 방법')
        elif prior.get('guide_only') and (CALCULATE.search(text) or set(found)&{'load_kw','energy_day','grid_mode','fuel_direct','electric_direct'}):
            found['guide_only'] = dict(key='guide_only',value=False,quote=text,label='자료 안내에서 수치 계산으로 전환')
        if not found and opening:
            found['review'] = dict(key='review',value=True,quote=opening[0],label='전기로 주말 시험 비교')
        if not found:
            return hold('바꿀 항목과 적용값을 알려주세요.')
        changes = {key:row['value'] for key,row in found.items()}
        proposed = prior.copy() if not place or prior.get('place') in (None,place) else {}
        if 'year' in changes and proposed.get('year') not in (None,changes['year']):
            proposed.pop('anchor',None)
            proposed.pop('anchor_start',None)
            proposed.pop('dated',None)
        if 'species' in changes and proposed.get('species') not in (None,changes['species']):
            for key in ('fuel_direct','electric_direct','uniform_factor','hour_profile','dated'):
                proposed.pop(key,None)
        if 'load_kw' in changes and 'energy_day' in changes:
            return hold('가동일당 추가 전력량과 시간대 평균 추가 전력 중 어느 값을 적용할지 알려주세요.')
        if 'load_kw' in changes:
            proposed.pop('energy_day',None)
        if 'energy_day' in changes:
            proposed.pop('load_kw',None)
        for mode in ('dated','hour_profile'):
            if mode in changes:
                proposed[mode] = {**proposed.get(mode,{}),**changes[mode]}
        proposed.update({key:value for key,value in changes.items() if key not in ('review','dated','hour_profile')})
        if 'excluded_months' in changes and not changes['excluded_months']:
            proposed.pop('exclusion_scope',None)
        choice = text in WEEKDAYS|EXCLUSIONS|OFF_DAYS|GRID_MODES or text=='일 전력량을 시험시간에 균등 배분'
        confirmed = (select(text,list(found.values()),'시험 기준 연도·토요일과 일요일·격주 기준일·비시험 운전, 굴뚝과 소비단 전력 계수를 원문에서 확인하세요.',
                            config) if config and not choice else [])
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 적용할 항목과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=changes,applied_fields=changes,
            proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',reason='원문 항목·단위 확인')
                       for row in confirmed])
    return reply(result['summary'],*missing(proposed,result['document']['work']))
