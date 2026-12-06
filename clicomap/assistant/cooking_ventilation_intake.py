"""Recognize explicitly scoped cooking exhaust inputs."""

import re

from clicomap.planning.cooking_ventilation import GROUP_INPUTS, INPUTS

from .extraction_grounding import MONEY_NUM, number_value


REPLAY = '현재 조리 배기 조건으로 다시 계산해줘'
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:사업|정책)')
TOPIC = re.compile(r'제과점|튀김점|튀김\s*가게|음식점|식당|조리\s*(?:매연|흄|배기)')
PURPOSES = (
    ('rank', re.compile(r'조리\s*시간.{0,30}(?:우선|순서|순위|기준|지원)|(?:가게|업소|점포)\s*수.{0,30}조리\s*시간')),
    ('service', re.compile(r'(?:점검|정비|세척|청소|교체).{0,12}(?:주기|간격).{0,30}(?:성능|효율|떨어|변화|늘리|줄이)|(?:주기|간격).{0,25}(?:성능|효율)')),
    ('duct', re.compile(r'(?:배기\s*)?덕트.{0,26}(?:한\s*건|한\s*곳|한\s*번|다른\s*매장|모든\s*매장|전용|상류.{0,8}하류)')),
    ('evidence', re.compile(r'민원.{0,28}(?:실측|측정).{0,20}(?:구분|비교|차이|보기|증거)|민원\s*(?:과|·|및)\s*실외\s*농도')),
)
EQUIPMENT = re.compile(r'덕트|배기\s*(?:장치|시설|설비)|조리\s*(?:흄|매연)|제과점.{0,15}튀김점')
SAME_SUBJECT = re.compile(r'^\s*(?:그럼|그러면|같은\s*(?:장치|업소|덕트)|(?:이|그|해당)\s*(?:장치|가게|덕트))')
FOLLOWUP = re.compile(r'조리\s*배기|(?:(?:제과점|튀김점)\s*자료)|점검\s*간격|민원\s*집계')
GROUPS = re.compile(r'(?P<bakery>제과점|빵집)|(?P<fryer>튀김점|튀김\s*가게)|(?P<afternoon>오후\s*(?:영업\s*)?(?:그룹|집단|업소|점포))')
AFTERNOON = re.compile(r'오후.{0,32}(?:별도|따로).{0,12}(?:그룹|집단|구분|두|나눠)')
SPECIES = re.compile(r'(?<![\w.])(?:PM\s*2\.5|PM\s*10|TSP)(?![\w.])|초미세먼지', re.I)
PARTICLE_REPLY = re.compile(
    r'\s*(?:입경(?:은|이)?\s*)?(?:PM\s*2\.5|PM\s*10|TSP|초미세먼지)\s*'
    r'(?:입(?:니다)|이(?:에요|요)|예요|(?:기준)?(?:으로|로)(?:\s*(?:계산|바꿔|변경|적용).{0,12})?|기준)?[.!]?\s*',
    re.I,
)
PRESSURE = r'(?:mg\s*/\s*(?:m[³3]|㎥))'
MICRO = r'(?:[µμu]g\s*/\s*(?:m[³3]|㎥))'
UNITS = {'곳':r'곳|개소', '시간/곳·년':r'시간(?:\s*/\s*곳[·/]년)?', 'g/시간':r'g\s*/\s*(?:시간|h)',
         '%':r'(?:%|퍼센트)(?!\s*(?:p(?![a-z])|포인트))', '개월':r'개월|달', 'kg/년':r'kg\s*/\s*년',
         'mg/m³':PRESSURE, 'µg/m³':MICRO, 'm³/시간':r'(?:m[³3]|㎥)\s*/\s*(?:시간|h)', '건':r'건', '일':r'일'}
AMOUNT = rf'(?P<number>[-−]?{MONEY_NUM})'
SEP = r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
TAIL = r'(?:입니다|이에요|예요|이요|로요|요)?[.!]?\s*'
UNSURE = re.compile(r'^\s*(?:[~∼]|(?:에서|부터|또는)\s*\d|이상|이하|미만|초과|아니라|말고)')
BARE_AMOUNT = re.compile(rf'\s*{AMOUNT}\s*(?:[a-z가-힣µμ³%/·]+)?{TAIL}', re.I)
PATTERNS = {
    'months_a':r'(?:기준|기존)\s*(?:관리|점검|세척)\s*(?:간격|주기)',
    'months_b':r'(?:대안|변경)\s*(?:관리|점검|세척)\s*(?:간격|주기)',
    'fresh_pct':r'(?:관리|세척|청소|교체)\s*직후\s*(?:제거\s*)?효율|초기\s*(?:제거\s*)?효율',
    'tested_month':r'효율\s*측정\s*시점|측정\s*경과',
    'tested_pct':r'경과\s*후\s*(?:제거\s*)?효율|경과\s*효율',
    'inlet_kg':r'(?:연간\s*)?장치\s*유입\s*(?:PM\s*)?질량',
    'duct_a':r'(?:덕트\s*)?(?:상류|장치\s*입구)\s*농도',
    'duct_b':r'(?:덕트\s*)?(?:하류|장치\s*출구)\s*농도',
    'flow_a':r'(?:덕트\s*)?(?:상류|장치\s*입구)\s*(?:배기\s*)?유량',
    'flow_b':r'(?:덕트\s*)?(?:하류|장치\s*출구)\s*(?:배기\s*)?유량',
    'complaints_a':r'(?:시행\s*)?(?:기준|기존|전)\s*민원(?:\s*건수)?',
    'complaints_b':r'(?:시행\s*)?(?:대안|후)\s*민원(?:\s*건수)?',
    'days_a':r'(?:시행\s*)?(?:기준|전)\s*(?:민원\s*)?집계\s*일수',
    'days_b':r'(?:시행\s*)?(?:대안|후)\s*(?:민원\s*)?집계\s*일수',
    'ambient_a':r'(?:시행\s*)?(?:기준|전)\s*실외\s*농도',
    'ambient_b':r'(?:시행\s*)?(?:대안|후)\s*실외\s*농도',
}
GROUP_PATTERNS = {'shops':r'업소\s*수|가게\s*수|점포\s*수|^',
                  'hours':r'(?:곳당|점포당|업소당)?\s*(?:연간\s*)?조리\s*시간',
                  'rate':r'(?:조리\s*중\s*)?(?:PM\s*)?발생률|시간당\s*(?:PM\s*)?발생량',
                  'removed':r'(?:전체\s*)?(?:질량\s*)?(?:저감|감축|제거)[율률]'}
TEXT_INPUTS = {
    'action': (
        ('restore', r'(?:청소|세척|교체).{0,12}(?:초기|직후)\s*효율.{0,8}(?:복원|회복)(?!\s*(?:안|않|못))'),
        ('inspect', r'점검만(?:\s*(?:하고|합니다|해요))?|(?:청소|세척|교체).{0,8}(?:그대로|변경\s*없)'),
    ),
    'paired_duct': (
        (True, r'상하류.{0,18}(?:같은|동일한)\s*(?:조리|운전)\s*조건|상류와 하류.{0,15}동시에\s*측정'),
        (False, r'상하류.{0,18}(?:조리|운전)\s*조건.{0,8}(?:다름|달라|다릅니다)'),
    ),
    'comparable_complaints': (
        (True, r'(?:전후\s*)?민원\s*집계\s*범위와\s*기준(?:은|이)?\s*(?:동일|같습니다|같아요)(?!\s*(?:하지\s*않|아님))'),
        (False, r'(?:전후\s*)?민원\s*집계\s*(?:범위|기준).{0,12}(?:다름|달라|다릅니다)'),
    ),
    'paired_ambient': (
        (True, r'(?:전후\s*)?실외\s*(?:측정\s*)?(?:지점|위치).{0,14}방법.{0,14}평균\s*시간.{0,12}(?:동일|같습니다|같아요)(?!\s*(?:하지\s*않|아님))'),
        (False, r'(?:전후\s*)?실외\s*(?:측정\s*)?(?:지점|위치|방법|평균시간).{0,16}(?:다름|달라|다릅니다)'),
    ),
}
MONTH_WORDS = {'한':1,'두':2,'석':3,'세':3,'넉':4,'네':4,'다섯':5,'여섯':6,'일곱':7,'여덟':8,'아홉':9,'열':10}
MONTH_N = r'(?:\d+|한|두|석|세|넉|네|다섯|여섯|일곱|여덟|아홉|열)'
MONTH_PAIR = re.compile(rf'(?P<a>{MONTH_N})\s*(?:개월|달)\s*(?P<change>에서|→|말고|아니라|대신)'
                        rf'\s*(?P<b>{MONTH_N})\s*(?:개월|달)(?!\s*/)')
MONTH_ROLE = re.compile(r'(?P<arm>기준|기존|대안|변경)\s*(?:점검|세척|관리|교체)\s*(?:주기|간격)'+SEP+r'$')
MONTH_EDIT = re.compile(r'^\s*(?:으로|로)\s*(?:바꿔|바꾸|줄여|줄이|늘려|늘리|조정|수정)')
OBSERVED_EFF = re.compile(rf'(?P<age>{MONTH_N})\s*(?:개월|달)\s*(?:경과|후)\s*(?:제거\s*)?효율{SEP}{AMOUNT}\s*(?:{UNITS["%"]})')


def opening(text, *, continuation=False):
    explicitly_same=continuation and SAME_SUBJECT.search(text)
    if not (TOPIC.search(text) and EQUIPMENT.search(text) or explicitly_same):
        return None
    return next((key for key, pattern in PURPOSES if pattern.search(text)), None)


def _number(text):
    return number_value(text.replace('−','-'))


def _months(text):
    return MONTH_WORDS[text] if text in MONTH_WORDS else int(text)


def _matcher(label, unit):
    return re.compile(rf'(?:{label}){SEP}{AMOUNT}\s*(?:{UNITS[unit]})(?!\s*/)',re.I)


def short_reply(text, pending):
    if pending in INPUTS and (match:=re.fullmatch(rf'\s*{AMOUNT}\s*(?:{UNITS[INPUTS[pending][1]]})\s*{TAIL}',text,re.I)):
        return _number(match['number'])
    return None


def extract(text, pending=None, previous=None):
    found = {}
    previous=previous or {}

    def add(key, value, quote):
        name = INPUTS[key][0] if key in INPUTS else key
        if key in found and found[key]['value']!=value:
            raise ValueError(f'{name}에 적용할 값을 하나 알려주세요.')
        found[key]=dict(key=key,label=name,value=value,quote=quote.strip())

    if (value:=short_reply(text,pending)) is not None:
        add(pending,value,text)
        return found
    if mode:=opening(text,continuation=bool(previous)):
        add('mode',mode,text)
    else:
        mode=previous.get('mode')
    for key, matcher in ((key,_matcher(label,INPUTS[key][1])) for key,label in PATTERNS.items()):
        for match in matcher.finditer(text):
            if not UNSURE.match(text[match.end():]):
                add(key,_number(match['number']),match[0])
    matches=list(GROUPS.finditer(text))
    for index,group in enumerate(matches):
        end=matches[index+1].start() if index+1<len(matches) else len(text)
        segment=text[group.end():end]
        for part,label in GROUP_PATTERNS.items():
            for match in _matcher(label,GROUP_INPUTS[part][1]).finditer(segment):
                if not UNSURE.match(segment[match.end():]):
                    add(group.lastgroup+'_'+part,_number(match['number']),text[group.start():group.end()+match.end()])
        if group.lastgroup=='afternoon' and any(key.startswith('afternoon_') for key in found):
            add('include_afternoon',True,group[0])
    if match:=AFTERNOON.search(text):
        add('include_afternoon',True,match[0])
    if found or PARTICLE_REPLY.fullmatch(text):
        for observation in SPECIES.finditer(text):
            raw=observation[0]
            add('pollutant','PM2.5' if raw=='초미세먼지' else raw.upper().replace(' ',''),raw)
    if mode=='service':
        for match in MONTH_PAIR.finditer(text):
            before,after=(_months(match[arm]) for arm in ('a','b'))
            if UNSURE.match(text[match.end():]):
                raise ValueError('관리 간격에 적용할 기간을 한 개 알려주세요.')
            lead=text[max(0,match.start()-30):match.start()]
            if role:=MONTH_ROLE.search(lead):
                key='months_a' if role['arm'] in ('기준','기존') else 'months_b'
                if previous.get(key) not in (None,before):
                    raise ValueError(f'{INPUTS[key][0]}의 현재 값과 다릅니다. 적용할 새 값을 알려주세요.')
                add(key,after,lead[role.start():]+match[0])
            elif match['change'] in ('말고','아니라','대신') or (
                    MONTH_EDIT.match(text[match.end():]) and 'months_a' in previous and 'months_b' in previous):
                raise ValueError('기준과 대안 관리 간격 중 어느 쪽을 바꿀까요? 항목과 새 값을 함께 알려주세요.')
            else:
                add('months_a',before,match[0])
                add('months_b',after,match[0])
        if match:=OBSERVED_EFF.search(text):
            add('tested_month',_months(match['age']),match[0])
            add('tested_pct',_number(match['number']),match[0])
    for key, options in TEXT_INPUTS.items():
        for value,pattern in options:
            if match:=re.search(pattern,text):
                add(key,value,match[0])
    return found
