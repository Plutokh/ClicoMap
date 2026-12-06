"""Extract storage, transport and comparable farm inputs with original spans."""

import re

from clicomap.planning.manure_storage import COUNTS, INPUTS, SITE_INPUTS

from .active_reply import defer_duplicate, one_purpose
from .extraction_grounding import number_value


REPLAY = '현재 분뇨 저장조 조건으로 다시 계산해줘'
RESET = re.compile(r'새\s*질문|처음부터|다른\s*(?:사업|정책)')
STORAGE = re.compile(r'저장\s*(?:조|탱크|단계|시설)')
MANURE = re.compile(r'돈사|양돈|돼지|분뇨|슬러리')
_COVER = r'(?:덮개|밀폐|뚜껑)'
COVER_ACTION = re.compile(rf'저장\s*(?:조|탱크|시설).{{0,16}}{_COVER}|(?:분뇨|슬러리)\s*{_COVER}')
COVER_EFFECT = re.compile(
    rf'{_COVER}[^.!?\n]{{0,45}}(?:암모니아|NH[₃3])[^.!?\n]{{0,18}}(?:줄|감축|저감|달라)|'
    rf'{_COVER}[^.!?\n]{{0,24}}(?:설치|적용)[^.!?\n]{{0,12}}(?:효과|감축량)',re.I)
NUMBER = r'-?\d[\d,]*(?:\.\d+)?'
SEP = r'\s*(?:은|는|이|가|을|를|:|=)?\s*'
END = r'(?:으로|로|입니다|이에요|예요|이요|요)?[.!]?'
UNCERTAIN = re.compile(r'^\s*(?:[~∼]|이상|이하|미만|초과|(?:이|가|은|는)?\s*(?:아니라|아니고|말고|아닙니다)|하지\s*않)')
PURPOSES = (
    ('stages', re.compile(r'축사.{0,24}저장\s*조.{0,24}(?:운반|운송)|단계별\s*(?:NH[₃3]|암모니아|배출|질소)|저장조.{0,18}(?:운반|운송).{0,15}(?:따로|구분|각각|분리)', re.I)),
    ('evidence', re.compile(r'두\s*수만|두\s*수로만|저장.{0,20}(?:근거|부족한\s*자료)|(?:저장조|덮개).{0,18}공개\s*자료')),
    ('interval', re.compile(r'반출\s*(?:주기|간격)[^.!?;\n]{0,34}(?:줄이|줄어|바뀌|바꾸|변경|비교)|덮개\s*효과[^.!?;\n]{0,18}(?:기간|주기|간격|변하|비교)')),
    ('rank', re.compile(r'덮개.{0,26}(?:먼저|우선|순위|고르)|(?:덮개|저장조)\s*지원\s*(?:대상|순위|우선)')),
    ('cover', COVER_EFFECT),
)
PURPOSE_TARGETS = tuple((mode,re.compile(pattern,re.I)) for mode,pattern in (
    ('stages',r'축사[^.!?\n]{0,36}저장\s*조[^.!?\n]{0,36}(?:운반|운송|나르)|단계별(?:로|\s*(?:NH[₃3]|암모니아|배출|질소))'),
    ('evidence',r'저장조.{0,9}공개\s*자료|필요한\s*현장\s*자료|두\s*수만'),
    ('interval',r'반출\s*(?:간격|주기)|체류\s*시간'),
    ('rank',r'덮개.{0,14}(?:순위|우선순위)|설치\s*우선순위'),
    ('cover',r'덮개\s*(?:설치\s*)?(?:총|전체)\s*감축|전체\s*저장조.{0,12}(?:감축|저감)'),
))
DAYS = r'(\d+)\s*(일|주)'
DAY_PAIR = re.compile(rf'{DAYS}\s*에서\s*{DAYS}\s*(?:으로|로|줄|바꿔|[,.]|$)')
DAY_EDIT = re.compile(rf'(?:반출\s*(?:간격|주기))(?:은|는|을|를)?\s*(?:다시\s*)?{DAYS}\s*(?:으로|로)\s*(?:바꿔|변경|늘|줄|해|다시)')
BARE_PAIR = re.compile(rf'\s*(?:그럼\s*)?{DAYS}\s*에서\s*{DAYS}\s*(?:으로|로)?\s*(?:줄여|바꿔|변경해)?\s*(?:줘요?|주세요)?[.!?]?\s*')
INTERVAL_TOPIC = re.compile(r'반출\s*(?:주기|간격)[^.!?;\n]{0,19}$')
SITES = re.compile(r'(?:^|[\n;.])\s*(?:농가|후보)\s*(?P<name>[A-Za-z0-9가-힣-]{1,16})\s*[:：]\s*(?P<data>[^;\n]+)')
KOREAN_COUNTS = {'한':1,'두':2,'세':3,'네':4,'다섯':5,'여섯':6,'일곱':7,'여덟':8,'아홉':9,'열':10,'열두':12}
COUNT_TEXT = '|'.join(sorted(KOREAN_COUNTS,key=len,reverse=True))
FARM_COUNT = re.compile(rf'(?:대상\s*농가\s*수|(?:양돈\s*)?농가|돈사)\s*{SEP}(?P<count>\d[\d,]*|{COUNT_TEXT})\s*(?:곳|개소|농가)')
COVER_COUNT = re.compile(rf'(?P<count>\d[\d,]*|{COUNT_TEXT})\s*(?:곳|개소|농가)(?:은|는|이|가|에)?\s*(?:이미|기존에|현재)?\s*임시\s*덮개(?:를|가)?\s*(?:쓰|씁|사용|설치|있)')
UNITS = {
    '곳': r'(?:곳|개소|농가)', '일': r'(?:일|주)', '두': r'(?:두|마리)',
    'kg-N/년': r'kg\s*[-–]?\s*n\s*/\s*(?:년|yr|year)', '%/일': r'(?:%|퍼센트)\s*/\s*(?:일|day)',
    '%': r'(?:%|퍼센트)(?!\s*/)', 'm³': r'(?:m[³3]|㎥)(?!\s*/)',
    'm³/일': r'(?:m[³3]|㎥)\s*/\s*(?:일|day)',
    'kg-N/두/년': r'kg\s*[-–]?\s*n\s*/\s*(?:두|마리)\s*/\s*년',
}
LABELS = {
    'farms': r'대상\s*농가\s*수',
    'covered': r'(?:현재|기존)\s*임시\s*덮개\s*농가\s*수',
    'animals': r'돼지\s*두수|사육\s*두수|돼지',
    'days_a': r'기준\s*반출\s*(?:간격|주기)',
    'days_b': r'대안\s*반출\s*(?:간격|주기)',
    'tan': r'저장\s*조\s*(?:연간\s*)?유입\s*(?:TAN|총\s*암모니아\s*질소)',
    'loss_rate': r'(?:무\s*덮개|덮개\s*없을\s*때)\s*(?:일|하루)\s*손실률',
    'current': r'(?:현재|기존|임시)\s*덮개\s*상대\s*손실\s*계수',
    'new': r'(?:신규|새|설치\s*후)\s*덮개\s*상대\s*손실\s*계수',
    'capacity': r'(?:유효|실효)\s*(?:저장\s*조?\s*)?용량',
    'inflow': r'(?:하루|일일)\s*(?:분뇨\s*)?유입량',
    'barn_tan': r'축사\s*(?:단계\s*)?유입\s*(?:TAN|총\s*암모니아\s*질소)',
    'barn_loss': r'축사\s*TAN(?:의)?\s*(?:암모니아\s*)?손실\s*(?:비율|률)',
    'haul_loss': r'(?:외부\s*)?(?:운반|운송)\s*TAN(?:의)?\s*(?:암모니아\s*)?손실\s*(?:비율|률)',
    'animal_tan': r'돼지\s*한\s*(?:두|마리)당\s*(?:축사\s*단계\s*)?유입\s*TAN',
}
VALUES = {
    key: re.compile(rf'(?<![\w/])(?:{expr}){SEP}(?P<num>{NUMBER})\s*(?P<unit>{UNITS[INPUTS[key][1]]})(?![\d/]|\.\d)',re.I)
    for key,expr in LABELS.items()
}
HYDRAULIC = (
    ('incomplete',r'(?:완전히|전량)\s*(?:반출하지|비우지)\s*않|반출\s*후\s*잔량이\s*(?:남|있)|일부만\s*반출'),
    ('complete',r'(?:유입(?:량)?이?\s*균등|균등\s*유입|매일\s*(?:같은|일정한)\s*양).{0,42}(?:수시가\s*아닌\s*)?(?:전량\s*반출|완전히\s*(?:비우|반출)|잔량\s*없이\s*반출)'),
)
COST = (
    (False,r'(?:설치\s*)?비용(?:은|이|가)?\s*(?:서로\s*)?다(?:릅|름|르)'),
    (True,r'(?:같은|동일한|동일\s*)\s*(?:설치\s*)?비용|(?:설치|농가별)\s*비용(?:은|이|가)?\s*(?:같|동일)'),
)


def names_project(text):
    return bool(MANURE.search(text) and (STORAGE.search(text) or COVER_ACTION.search(text)))


def opening(text, active=False):
    text = SITES.sub('\n',text)
    if active and (intent:=one_purpose(text,PURPOSE_TARGETS)):
        return intent
    if not (names_project(text)
            or (active and (STORAGE.search(text) or INTERVAL_TOPIC.search(text) or
                            (DAY_PAIR.search(text) and re.search(r'반출\s*(?:주기|간격)',text))))):
        return None
    return next(((mode, match[0]) for mode, pattern in PURPOSES if (match:=pattern.search(text))), None)


def _amount(raw, unit=''):
    n = number_value(raw)
    return n * 7 if unit == '주' else n


def single_amount(text, key):
    if key in INPUTS:
        unit = UNITS[INPUTS[key][1]]
        match = re.fullmatch(rf'\s*({NUMBER})\s*({unit})\s*{END}\s*',text,re.I)
        if match:
            return _amount(*match.groups())
    return None


def extract(text, pending, old, *, infer_purpose=True, questions=None):
    active = bool(old)
    found = {}

    def add(key, value, quote, label=None):
        if key.rsplit('.',1)[-1] in COUNTS and isinstance(value,float) and value.is_integer():
            value = int(value)
        label = label or (INPUTS[key][0] if key in INPUTS else key)
        if key in INPUTS and defer_duplicate(found,key,value,quote,label,questions):
            return
        if key in found and found[key]['value'] != value:
            raise ValueError('같은 항목에 두 값이 있습니다. 적용할 조건과 단위를 확인해 주세요.')
        found[key] = dict(key=key, value=value, label=label, quote=quote.strip())

    if (value:=single_amount(text, pending)) is not None:
        add(pending, value, text)
        return found
    if infer_purpose and (intent:=opening(text, active)):
        add('mode', *intent)
    mode = found.get('mode',{}).get('value',old.get('mode'))
    for line in SITES.finditer(text):
        if mode not in ('rank','cover'):
            continue
        code = line['name'].upper()
        if code.isascii() and not any(ch.isalnum() for ch in code):
            raise ValueError('농가를 A, B 또는 1, 2처럼 구분해 주세요.')
        for key in SITE_INPUTS:
            for match in VALUES[key].finditer(line['data']):
                if not UNCERTAIN.match(line['data'][match.end():]):
                    quote = text[line.start():line.start('data')+match.end()].lstrip(' ;.\n').strip()
                    add(f'sites.{code}.{key}', _amount(match['num'],match['unit']), quote,
                        f'농가 {code} · {INPUTS[key][0]}')
    segments = SITES.sub('\n',text)
    for key, matcher in VALUES.items():
        if mode in ('rank','cover') and key in SITE_INPUTS:
            continue
        for match in matcher.finditer(segments):
            if not UNCERTAIN.match(segments[match.end():]):
                add(key,_amount(match['num'],match['unit']),match[0])
    for key,matcher in (('farms',FARM_COUNT),('covered',COVER_COUNT)):
        if (match:=matcher.search(segments)) and not UNCERTAIN.match(segments[match.end():]):
            value=match['count']
            add(key,KOREAN_COUNTS[value] if value in KOREAN_COUNTS else _amount(value),match[0])
    if mode == 'interval':
        if pair:=next((match for match in DAY_PAIR.finditer(segments)
                       if INTERVAL_TOPIC.search(segments[:match.start()])),None) or (BARE_PAIR.fullmatch(segments) if active else None):
            add('days_a',_amount(*pair.groups()[:2]),pair[0])
            add('days_b',_amount(*pair.groups()[2:]),pair[0])
        elif active and (change:=DAY_EDIT.search(segments)):
            add('days_b',_amount(*change.groups()),change[0])
    for key, checks in (('hydraulic',HYDRAULIC),('equal_cost',COST)):
        for value, pattern in checks:
            if (match:=re.search(pattern,segments)) and not UNCERTAIN.match(segments[match.end():]):
                add(key,value,match[0])
                break
    return found
