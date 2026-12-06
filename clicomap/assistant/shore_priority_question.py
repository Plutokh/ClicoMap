"""Bind each shore-power input to the named vessel class before calculating."""

from copy import deepcopy
import re

from clicomap.reporting.shore_priority import ACTIVITY, GLOBAL, KIND, SHIPS, SPECS, build, label, missing

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, NUM, number_value
from .provider import ProviderError
from .region_intake import is_region_reply, resolve
from .shore_cost_boundary_question import ATTACH, TAIL
from .source_selection import select


ALIASES = {'container':r'컨테이너\s*선(?:박)?','agency':r'관공선(?:박)?|공공\s*선박',
           'ferry':r'여객선|크루즈선','tanker':r'유조선','tug':r'예인선'}
VESSEL = re.compile('|'.join(f'(?P<{key}>{pattern})' for key,pattern in ALIASES.items()))
BERTH = re.compile(r'부두|선석|접안|정박|육상\s*(?:전력|전원)|\bAMP\b',re.I)
PORT = re.compile(r'부산\s*신항|부산항|인천항|광양항|울산항|당진항|평택항|여수항|목포항|군산항|포항항|동해항')
OPEN = re.compile(r'우선|어디에\s*먼저|어느\s*쪽|유리|참여|접속|연결|전력|설비\s*지출|연료\s*절감')
SAME_BERTH = re.compile(r'(?:같은|동일한|한|공통)\s*(?:부두|선석)')
MULTI_SHORE = re.compile(r'선종별|두\s*선종|우선\s*순위|어디에\s*먼저|어느\s*(?:선종|배|쪽).{0,30}먼저|중\s*어디')
LAND_POWER = re.compile(r'육상\s*(?:전력|전원)|\bAMP\b',re.I)
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:항만|부두|선석)')
SEPARATE = re.compile(r'다른\s*시간대|시간대가\s*겹치지\s*않|정박\s*시간이\s*겹치지\s*않')
OVERLAP = re.compile(r'같은\s*시간대에\s*(?:접안|정박)|시간대가\s*겹칩|동시\s*(?:정박|접안)')
CASH = re.compile(r'선사.{0,26}(?:연료\s*(?:절감|비)|운영비).{0,36}항만\s*공사|항만\s*공사.{0,15}(?:설비비|지출|운영비)')
TIME = re.compile(r'(?:대기\s*시간|접속\s*준비).{0,48}(?:함께\s*넣|구분|빼나|포함해도)|'
                  r'(?:접안|정박)\s*시간.{0,48}(?:실제\s*(?:전력\s*)?(?:공급|연결|접속)\s*시간).{0,18}(?:넣|구분|포함)')
PRICE = re.compile(r'(?:한밤|심야|야간|경부하|주간|낮).{0,24}(?:단가|요금)|전력\s*요금|시간대별\s*비용|단일\s*전력\s*단가')
NET = re.compile(r'순\s*(?:NOx\s*)?감축|(?:계통|발전단|발전소|전력\s*공급).{0,22}포함',re.I)
LOCAL = re.compile(r'(?:부두|항내|현장|선박)에서.{0,16}(?:배출|감축)|직접\s*(?:NOx|감축|배출)',re.I)
PRIORITY = re.compile(r'우선\s*순위|어디에\s*먼저|어느\s*선종.{0,14}먼저')
SHARE = re.compile(r'참여\s*(?:율|가|는|을)|계획\s*대비')
CALL_SHARE = r'계획\s*(?:(?:접안|항차)(?:\s*횟수)?\s*)?대비\s*참여(?:율|\s*비율)|참여가\s*계획의|참여율|성공\s*접속\s*(?:비율|률)'
PLANNED_CALLS = r'계획(?:한)?\s*(?:접안|항차)(?:\s*횟수)?(?:의|\s*대비)'
CONNECTED_SHARE = r'%\s*(?:만|는|를|을)?\s*(?:(?:육상\s*)?(?:전력|전원)(?:을|를|에)?\s*)?(?:연결|접속|참여|공급)'
BARE_SHARE = re.compile(rf'(?:그럼\s*)?(?:{CALL_SHARE}|접속률){ATTACH}(?P<rate>{NUM})\s*%\s*(?:(?:로)?\s*(?:바꿔|수정해|적용해)(?:\s*(?:줘|주세요))?|(?:입니다|이에요))?[.!?]?$')
UNKNOWN_SHARE = re.compile(rf'(?:접속률|연결\s*비율){ATTACH}(?P<rate>{NUM})\s*%')
CALL_BASIS = re.compile(r'(?:계획한?\s*)?(?:접안|항차)(?:\s*(?:횟수|건수))?\s*(?:대비|기준|중)')
CONFIRM_CALL_BASIS = re.compile(rf'(?:네[.,]?\s*)?{CALL_BASIS.pattern}\s*(?:입니다|이에요|예요|이요|으로요)?[.!?]?$')
ADD = re.compile(r'추가|도\s*(?:함께|같이|넣|포함)')
INSTEAD = re.compile(r'\s*(?:은|는|을|를)?\s*(?:대신(?:에)?|빼고|말고)\s*')
HOURS = r'(?:시간|h)(?![A-Za-z])(?:\s*/\s*(?:회|항차))?'
KW = r'kW(?![A-Za-z/]|\s*축)'
KWH_YEAR = r'kWh\s*/\s*년'
FACTOR = r'g\s*/\s*kWh(?![A-Za-z]|\s*축)'
PRICE_UNIT = r'원\s*/\s*kWh'
TARIFF_TERM = r'(?:(?:육상\s*)?(?:전력|전기)\s*)?(?:변동\s*)?(?:단가|요금)'
REPLACEMENT_TARIFF = re.compile(rf'\s*(?:이|가|은|는)?\s*(?:아니고|아니라|말고|대신)\s*(?P<v>{NUM})\s*{PRICE_UNIT}',re.I)
TARIFF_CORRECTION = re.compile(rf'(?P<old>{NUM})\s*{PRICE_UNIT}(?={REPLACEMENT_TARIFF.pattern})',re.I)
SHIP_PATTERNS = {
    'plan':(r'(?:연간\s*)?계획\s*(?:접안\s*(?:횟수)?|항차\s*(?:횟수)?)|연간\s*(?:접안|항차)\s*계획',r'(?:회|항차)\s*/\s*년'),
    'share':(CALL_SHARE,r'%'),
    'stay':(r'(?:회당\s*)?(?:정박|접안)\s*시간',HOURS),
    'wait':(r'(?:회당\s*)?접안\s*후\s*(?:전력\s*연결\s*전\s*)?대기(?:\s*시간)?',HOURS),
    'setup':(r'접속\s*준비(?:\s*시간)?',HOURS),
    'release':(r'(?:접속\s*)?해제(?:\s*시간)?',HOURS),
    'hours':(r'(?:회당\s*)?실제\s*(?:전력\s*)?(?:접속|연결|공급)\s*시간',HOURS),
    'kw':(r'(?:평균\s*)?대체\s*전기\s*부하|(?:육상전력|접속)\s*(?:평균\s*)?전기\s*부하',KW),
    'actual':(r'(?:실제\s*연간|연간\s*실제)\s*(?:육상전력\s*)?(?:사용량|전력량|계량값)',KWH_YEAR),
    'factor':(r'선내\s*전기\s*생산\s*(?:기준\s*)?NOx\s*(?:배출\s*)?계수',FACTOR),
    'night':(r'(?:회당\s*)?(?:야간|심야)\s*(?:접속|공급|연결)\s*시간',HOURS),
    'night_actual':(r'(?:실제\s*연간|연간\s*실제)\s*(?:야간|심야)\s*(?:사용량|계량값)',KWH_YEAR),
    'fuel_price':(r'(?:회피\s*연료비|피한\s*연료비)\s*단가',PRICE_UNIT),
}
GLOBAL_PATTERNS = {
    'grid':(r'(?:공통\s*)?소비단\s*전력\s*NOx\s*(?:배출\s*)?계수',FACTOR),
    'day_price':(rf'(?:주간|낮)(?:\s*{TARIFF_TERM}|에(?:는)?)?',PRICE_UNIT),
    'night_price':(rf'(?:야간|심야|한밤|밤)(?:\s*{TARIFF_TERM}|에(?:는)?)?',PRICE_UNIT),
    'flat_price':(rf'단일\s*{TARIFF_TERM}|(?:{TARIFF_TERM}\s*(?:은|는|을|를)?\s*)?밤낮\s*구분\s*없이',PRICE_UNIT),
    'port_capex':(r'항만\s*공사\s*(?:공통\s*)?(?:초기\s*)?설비비',r'원(?!\s*/)'),
    'port_opex':(r'항만\s*공사\s*(?:공통\s*)?연간\s*운영비',r'원\s*/\s*년'),
}
def _numbers(clause, pattern, unit, *, money=False, tariff=False):
    amount = MONEY_NUM if money else NUM
    for match in re.finditer(rf'(?:{pattern}){ATTACH}(?P<v>{amount})\s*(?:{unit})',clause,re.I):
        replacement = REPLACEMENT_TARIFF.match(clause, match.end()) if tariff else None
        applied = replacement or match
        tail = clause[applied.end():]
        if re.match(NEG,tail) or re.match(r'\s*(?:(?:하)?지\s*않|아니고|아닙니다)',tail):
            continue
        if re.match(TAIL,tail):
            raise ValueError('범위를 적용할 때는 한 번에 비교할 값을 하나씩 알려주세요.')
        yield number_value(applied['v']), clause[match.start():applied.end()]


def _intake(text, groups, pending):
    items = {}

    def put(key,value,quote,description=None):
        if key in items and items[key]['value']!=value:
            raise ValueError((description or label(key))+'에 사용할 조건 하나를 알려주세요.')
        items[key] = dict(key=key,value=value,quote=quote,label=description or label(key))

    matches = list(VESSEL.finditer(text))
    scoped = [(match.lastgroup,text[match.end():matches[i+1].start() if i+1<len(matches) else len(text)])
              for i,match in enumerate(matches) if match.lastgroup in groups]
    if not matches:
        waiting = {key.split('__')[0] for key in pending if '__' in key}
        if len(waiting)==1:
            scoped = [(waiting.pop(),text)]
    for ship,clause in scoped:
        for field,(pattern,unit) in SHIP_PATTERNS.items():
            for value,quote in _numbers(clause,pattern,unit):
                put(ship+'__'+field,value,quote)
        for value,quote in _numbers(clause,PLANNED_CALLS,CONNECTED_SHARE):
            put(ship+'__share',value,quote)
        for value,quote in _numbers(clause,r'연간\s*계획\s*(?:접안|항차)(?:\s*횟수)?',r'(?:회|항차)(?!\s*/)'):
            put(ship+'__plan',value,quote)
    if not matches and not scoped:
        for field,(pattern,unit) in SHIP_PATTERNS.items():
            if any(_numbers(text,pattern,unit)):
                raise ValueError('어느 선종의 값인지 함께 알려주세요. '+', '.join(SHIPS[key] for key in groups)+'을 비교하고 있습니다.')
    for key,(pattern,unit) in GLOBAL_PATTERNS.items():
        for value,quote in _numbers(text,pattern,unit,money=key.startswith('port_'),tariff=key.endswith('_price')):
            put(key,value,quote)
    return list(items.values())


def _share_edit(text, groups, matches, pending):
    """Carry a stated percentage until its vessel and denominator are known."""
    waiting = pending.get('share_edit')
    if waiting and (ship := VESSEL.match(text)) and re.fullmatch(
            r'\s*(?:쪽\s*)?(?:에|이요|요|입니다|이에요|에요|으로(?:만)?|에만)?[.!?]?',text[ship.end():]):
        if ship.lastgroup in groups:
            return {**waiting,'ship':ship.lastgroup}, text
    if waiting and waiting['ship'] and CONFIRM_CALL_BASIS.fullmatch(text):
        return {**waiting,'calls':True}, text
    if not matches and (amount:=BARE_SHARE.fullmatch(text)):
        expected = {key.split('__')[0] for key in pending.get('keys',()) if key.endswith('__share')}
        ship = next(iter(expected)) if len(expected)==1 else None
        return dict(value=number_value(amount['rate']),quote=amount[0],ship=ship,
                    calls='접속률' not in amount[0]), amount[0]
    edits = []
    for amount in UNKNOWN_SHARE.finditer(text):
        if re.match(NEG,text[amount.end():]) or re.search(r'성공\s*$',text[:amount.start()]):
            continue
        owner = next((match for match in reversed(matches) if match.end()<=amount.start()),None)
        prefix = text[owner.end() if owner else 0:amount.start()]
        edits.append((dict(value=number_value(amount['rate']),quote=amount[0],ship=owner.lastgroup if owner else None,
                           calls=bool(CALL_BASIS.search(prefix))), amount[0]))
    if len(edits)>1:
        raise ValueError('선종별 접속률의 기준을 먼저 확인해 주세요. 계획 접안 횟수 대비 참여율이면 선종별 참여율로 입력할 수 있습니다.')
    if edits:
        return edits[0]
    return None, None


def _mode(text, old):
    if match := CASH.search(text):
        return 'cash',match[0]
    if match := TIME.search(text):
        return 'time',match[0]
    if match := NET.search(text):
        return 'net',match[0]
    if match := LOCAL.search(text):
        return 'local',match[0]
    if match := PRICE.search(text):
        return ('cash' if old=='cash' else 'price'),match[0]
    if match := PRIORITY.search(text):
        return 'preference',match[0]
    if (match := SHARE.search(text)) and (old is None or re.search(r'유리|우선|감축량|순위|효과',text)):
        return 'preference',match[0]
    return None,None


def _merge(old,updates):
    fields = {**old,**updates}
    if old.get('region') and 'region' in updates and old['region']!=updates['region']:
        fields = {'ships':fields['ships'],'intent':fields['intent'],'ranking':fields.get('ranking','local'),**updates}
    groups = fields['ships']
    if set(groups)!=set(old.get('ships',())) and 'separate_windows' not in updates:
        fields.pop('separate_windows',None)
    fields = {key:value for key,value in fields.items() if '__' not in key or key.split('__')[0] in groups}
    if 'flat_price' in updates and not {'day_price','night_price'}&updates.keys():
        fields.pop('day_price',None)
        fields.pop('night_price',None)
    if {'day_price','night_price'}&updates.keys() and 'flat_price' not in updates:
        fields.pop('flat_price',None)
    for ship in groups:
        prefix = ship+'__'
        if prefix+'actual' in updates:
            if old.get(prefix+'actual')!=updates[prefix+'actual'] and prefix+'night_actual' not in updates:
                fields.pop(prefix+'night_actual',None)
        elif prefix+'actual' in fields and any(prefix+key in updates for key in ACTIVITY):
            raise ValueError(SHIPS[ship]+'에는 연간 계량값이 있습니다. 계획으로 전환하려면 “'+SHIPS[ship]+' 연간 실적 제외”를 함께 적어 주세요.')
    return fields


def try_respond(previous,text,regions,*,config=None):
    old = previous or {}
    active = old.get('route')==KIND and not RESET.search(text)
    matches = list(VESSEL.finditer(text))
    names = list(dict.fromkeys(match.lastgroup for match in matches))
    opening = len(names)>=2 and OPEN.search(text) and (
        SAME_BERTH.search(text) or LAND_POWER.search(text) and MULTI_SHORE.search(text))
    if not opening and not active:
        return None
    if active and not opening and re.search(r'보일러|운행\s*제한|소각장|도장\s*시설|내일.{0,15}농도',text):
        return None
    from .conversation import new_state

    saved = deepcopy(old or new_state())
    archive_result(saved)
    fields = saved['fields'] if active else {}
    recheck = (old.get('pending_recheck') or {}) if active else {}
    pending = tuple(recheck.get('keys',()))
    question = ((saved['question']+'\n추가 조건: ' if active else '')+text)[-4000:]
    state = new_state()
    state.update(route=KIND,fields=deepcopy(fields),revision=saved['revision']+1,history=saved['history'],
                 question=question,messages=[*saved['messages'][-38:],dict(role='user',content=text)])

    def reply(content,keys=(),prompt=''):
        if prompt:
            state['clarification'] = dict(prompt=prompt, choices=[],reason='같은 부두와 연도에서 선종별 조건을 확인합니다.')
        if keys:
            state['pending_recheck'] = dict(keys=list(keys),prompt=prompt,origin=KIND)
        state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(content,prompt)))))
        return state

    def hold(prompt, *, share_edit=None, choices=()):
        if active and old.get('result'):
            state.update(result=old['result'],result_revision=result_revision(old))
        reply('',pending,prompt)
        if share_edit is not None:
            state['pending_recheck'] = dict(keys=[],prompt=prompt,origin=KIND,share_edit=share_edit)
            state['clarification']['choices'] = list(choices)
            state['view_request']='대화'
        elif recheck.get('share_edit'):
            state['pending_recheck'] = recheck
        return state

    try:
        groups = names if opening else fields['ships']
        if active and ADD.search(text):
            groups = list(dict.fromkeys([*fields['ships'],*names]))
        if active and len(matches)==2 and INSTEAD.fullmatch(text[matches[0].end():matches[1].start()]):
            if names[0] not in fields['ships'] or len(names)<2 or names[1] in fields['ships']:
                return hold('현재 비교에서 뺄 선종과 새로 넣을 선종을 알려주세요.')
            groups = [names[1] if group==names[0] else group for group in fields['ships']]
        code, problem = resolve(text,regions)
        if problem and (opening or re.search(r'평가\s*지역|시군구',text)):
            return hold(str(problem))
        share, anchor = _share_edit(text,groups,matches,recheck) if active else (None,None)
        if share and not 0<=share['value']<=100:
            return hold('계획 대비 참여율은 0%부터 100%까지 입력해 주세요.')
        if share and share['ship'] not in groups:
            return hold(f"{share['value']:g}%를 어느 선종에 적용할까요?",share_edit=share,
                        choices=[SHIPS[ship] for ship in groups])
        if share and not share['calls']:
            return hold(f"{SHIPS[share['ship']]} {share['value']:g}%는 계획한 접안 횟수 중 실제 연결할 비율인가요? "
                        '접안시간 중 연결시간의 비율이면 회당 실제 연결시간을 알려주세요.',share_edit=share,
                        choices=['접안 횟수 기준입니다'])
        items = _intake(text,groups,pending) if not (share and BARE_SHARE.fullmatch(text)) else []

        def add(key,value,quote,title):
            items.append(dict(key=key,value=value,quote=quote,label=title))

        if share:
            key = share['ship']+'__share'
            if not any(item['key']==key for item in items):
                add(key,share['value'],anchor,label(key))
                if share['quote']!=anchor:
                    items[-1]['previous_user_quote'] = share['quote']
        if active and not items and (correction:=TARIFF_CORRECTION.match(text)):
            if fields.get('flat_price')!=number_value(correction['old']):
                return hold('어느 요금을 바꾸나요? 주간·야간·단일 단가 중 변경할 항목을 알려주세요.')
            revised = REPLACEMENT_TARIFF.match(text,correction.end())
            if re.match(TAIL,text[revised.end():]):
                return hold('이번에 적용할 단일 전력 단가를 하나로 알려주세요.')
            add('flat_price',number_value(revised['v']),text[:revised.end()],label('flat_price'))
        if groups!=fields.get('ships'):
            add('ships',groups,text,'비교 선종')
        if code and (opening or is_region_reply(text,code,regions)):
            name = next(row['name'] for row in regions if row['code']==code)
            if name!=fields.get('region'):
                add('region',name,text,'비교 지역')
        elif (port:=PORT.search(text)) and port[0]!=fields.get('region') and (
                opening or re.match(r'\s*(?:지역|항만|부두|이번에는|장소)',text) or text.strip(' .!?')==port[0]):
            add('region',port[0],port[0],'비교 지역')
        if match := OVERLAP.search(text) or SEPARATE.search(text):
            add('separate_windows',not bool(OVERLAP.search(text)),match[0],'접안 시간대 겹침 여부')
        intent, quote = _mode(text,fields.get('intent'))
        if intent=='preference':
            intent = fields.get('ranking','local')
        if intent is None and (tariff:=next((item for item in items if item['key'] in ('day_price','night_price','flat_price')),None)):
            intent, quote = ('cash' if fields.get('intent')=='cash' else 'price'), tariff['quote']
        if intent is None and opening and not active:
            intent, quote = 'local',BERTH.search(text)[0]
        if intent and intent!=fields.get('intent'):
            add('intent',intent,quote,'비교 목적')
        elif (match := PRIORITY.search(text)) and active and not items:
            add('intent',intent,match[0],'기존 우선순위 다시 보기')
        if intent in ('local','net') and fields.get('ranking','local')!=intent:
            add('ranking',intent,quote,'NOx 비교 경계')
        cleared = []
        for match in VESSEL.finditer(text):
            command = re.match(r'\s*(?:연간\s*)?(?:실적|계량값)\s*(?:은|을)?\s*(?:제외|빼)',text[match.end():])
            if command and match.lastgroup in groups:
                if any(item['key']==match.lastgroup+'__actual' for item in items):
                    raise ValueError('같은 선종의 연간 실적은 새로 입력하거나 해제할 수 있습니다. 이번에 적용할 쪽을 골라 주세요.')
                cleared.append(match.lastgroup)
                quote = text[match.start():match.end()+command.end()]
                add(match.lastgroup+'__actual',None,quote,'연간 계량값 사용 해제')
        if not items:
            if active and any(key in groups for key in names):
                return hold('바꿀 조건의 값과 단위를 함께 알려주세요.')
            return None
        updates = {item['key']:item['value'] for item in items}
        if cleared:
            fields = {key:value for key,value in fields.items()
                      if not any(key in (ship+'__actual',ship+'__night_actual') for ship in cleared)}
            for ship in cleared:
                updates.pop(ship+'__actual')
        proposed = _merge(fields,updates)
        confirmed = select(text,items,'같은 부두의 각 선종과 공통 입력을 구분하세요. '
                           '정박시간과 실제 접속시간, 전기부하와 선내 축출력, 선사 비용과 공통 항만공사 지출을 구분하세요. '
                           'previous_user_quote가 있으면 앞서 제시한 비율입니다. 이번 답에서 해당 선종 또는 접안 횟수 기준을 확인합니다.',
                           config) if config is not None else []
        result = build(proposed,question)
    except ProviderError as error:
        state['extraction'] = dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
        return hold('이번 입력을 AI가 확인하지 못했습니다. 적용할 조건과 단위를 다시 알려주세요.')
    except (ValueError,OverflowError) as error:
        return hold(str(error))
    state.update(fields=proposed,result=result)
    if confirmed:
        verified = {row['key']:row['value'] for row in confirmed}
        state['extraction'] = dict(message=text,interpreter='compatible_llm',ai_updates=verified,applied_fields=verified,
                                   proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],
                                                   status='accepted',
                                                   reason=('앞선 비율과 이번 답변을 대조해 적용' if 'previous_user_quote' in row
                                                           else '조건과 단위를 원문에서 확인')) for row in confirmed])
    return reply(result['summary'],*missing(proposed,result['document']['work']))
