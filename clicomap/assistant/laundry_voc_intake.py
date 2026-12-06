"""Ground laundry inputs in explicit units, matched baselines and bound replies."""

import re

from clicomap.planning.laundry_voc import SPECS

from .extraction_grounding import MONEY_NUM, number_value


TOPIC = re.compile(r'세탁소|드라이\s*클리닝|회수\s*건조기|일체형\s*세탁기')
REPLAY = '현재 세탁소 조건으로 다시 계산해줘'
END = r'(?:입(?:니다|력)|이(?:에요|요)|예요|으로요|로요|요)?[.!]?'
VALUE = rf'(?P<num>[-−]?{MONEY_NUM})'
LITRE = r'(?:L|ℓ|리터)(?:\s*/\s*년)?'
UNITS = {'L/년': LITRE, 'g/L': r'g\s*/\s*(?:L|ℓ)', '%': r'(?:%|퍼센트)(?!\s*(?:p(?![a-z])|포인트))', '대': r'대(?![안상기])',
         '원/대': r'원(?:\s*/\s*대)?', '원/kg': r'원\s*/\s*(?:kg|㎏)', '원': '원',
         '원/년': r'원(?:\s*/\s*년)?',
         'kg/년': r'(?:kg|㎏)(?:\s*/\s*년)?'}
SYNTAX = {
    'base_l': r'(?:기준|기존)\s*(?:연간\s*)?(?:용제\s*)?(?:사용)?량',
    'policy_l': r'(?:대안|교체\s*후)\s*(?:연간\s*)?(?:용제\s*)?(?:사용)?량',
    'base_purchase_l': r'(?:기준|기존)\s*(?:연간\s*)?(?:용제\s*)?구매량',
    'policy_purchase_l': r'(?:대안|교체\s*후)\s*(?:연간\s*)?(?:용제\s*)?구매량',
    'base_content': r'(?:기준|기존)\s*(?:제품\s*)?(?:VOC\s*)?함유량',
    'policy_content': r'(?:대안|교체\s*후)\s*(?:제품\s*)?(?:VOC\s*)?함유량',
    'base_air': r'(?:기준|기존)\s*(?:공기\s*)?(?:배출|방출)\s*분율',
    'policy_air': r'(?:대안|교체\s*후)\s*(?:추가\s*회수\s*전\s*)?(?:공기\s*)?(?:배출|방출)\s*분율',
    'working_share': r'회수기\s*가동\s*(?:몫|비중)(?:\s*\(대안\s*방출잠재량\s*기준\))?|(?:배출|방출)\s*잠재량\s*기준\s*(?:가동|작업)\s*(?:몫|비중)',
    'incremental_recovery': r'(?:가동\s*(?:부분|업소)\s*)?(?:(?:회수기\s*)?추가\s*회수율|총\s*방출\s*대비\s*회수율)',
    'washer_count': r'(?:일체형\s*세탁기|밀폐형\s*세탁기)\s*(?:대수|지원)?',
    'dryer_count': r'(?:회수\s*건조기|용제\s*회수기|회수기)\s*(?:대수|지원)?',
    'washer_grant': r'(?:일체형\s*세탁기|밀폐형\s*세탁기)\s*(?:대\s*당\s*)?보조금',
    'dryer_grant': r'(?:회수\s*건조기|용제\s*회수기|회수기)\s*(?:대\s*당\s*)?보조금',
    'waste': r'(?:연간\s*)?(?:외부\s*위탁\s*)?폐용제\s*(?:량|반출량|처리량)',
    'disposal_rate': r'(?:폐용제\s*)?처리\s*단가|(?:폐용제\s*)?(?:kg|㎏)\s*당\s*처리\s*(?:비|비용)',
    'city_capital': r'(?:설치(?:비|\s*지원)\s*)?시비',
    'owner_capital': r'(?:설치\s*|점주\s*)?자부담(?:금)?',
    'annual_operation': r'연간\s*(?:실제\s*)?운영비|(?:실제\s*)?운영비\s*\(\s*연간\s*\)',
}
SEP = r'\s*(?:은|는|이|가|을|를|도|만|:|=)?\s*'
MATCHERS = {key: re.compile(rf'(?:{label}){SEP}{VALUE}\s*(?:{UNITS[SPECS[key][1]]})(?!\s*/)', re.I)
            for key, label in SYNTAX.items()}
PAIR = re.compile(rf'(?<![\d,.])(?P<a>[-−]?\d[\d,.]*)\s*{LITRE}\s*(?:에서|→)\s*(?P<b>[-−]?\d[\d,.]*)\s*{LITRE}(?!\s*/)', re.I)
PAIR_FIELD = re.compile(r'(기존|기준|대안|교체\s*후)\s*(?:연간\s*)?(?:용제\s*)?(?:사용량|구매량|량)'+SEP+r'$')
PAIR_EDIT = re.compile(r'^\s*(?:으로|로)\s*(?:바꿔|바꾸|올려|늘려|낮춰|줄여|바뀌|수정|조정)')
COMMON = re.compile(rf'(?:함유량\s*(?:은|도)?\s*)?(?:(?:기존|기준)\s*(?:과|및|·|와)\s*대안\s*)?'
                    rf'(?:둘\s*다|모두|공통(?:으로)?)\s*(?:VOC\s*)?(?:함유량\s*)?{VALUE}\s*g\s*/\s*(?:L|ℓ)', re.I)
MODE = (
    ('public', re.compile(r'(?:서울.{0,20}(?:실적|사례|공개|지원\s*기준|연구원)|(?:공개|과거)\s*(?:사업|검증|실적|사례).{0,15}서울)')),
    ('evidence', re.compile(r'구매량.{0,15}(?:만|어디까지)|측정(?:치|값|자료)?\s*(?:없이|없)|구매\s*장부')),
    ('ledger', re.compile(r'(?=[^\n]*시비)(?=[^\n]*자부담)(?=[^\n]*운영비)'
                         r'[^\n]*(?:항목별|각각|별도|따로|분리|나눠|나누|표시|구분)[^\n]*')),
    ('cost', re.compile(r'폐용제.{0,12}처리\s*(?:비|단가)|(?:일체형.{0,6}세탁기|회수\s*건조기|회수기)\s*(?:대\s*당\s*)?보조금|(?:기기\s*보조|장비\s*보조금).{0,15}(?:나눠|분리|얼마|비교|계산)')),
    ('operation', re.compile(r'회수기.{0,20}(?:운전|가동)|점주\s*절반|가동\s*(?:몫|비중)|추가\s*회수율')),
)
ANNUAL_COST = re.compile(rf'(?:실제\s*)?운영비{SEP}{VALUE}\s*원\s*/\s*년', re.I)
AMOUNT_ONLY = re.compile(rf'\s*{VALUE}\s*(?:[a-z가-힣ℓ㎏%/]+)?{END}\s*', re.I)
AMBIGUOUS = re.compile(r'^\s*(?:[~∼]|(?:에서|부터|또는|혹은)\s*\d|이상|이하|미만|초과|아니라|아니고|말고)')
RESET = re.compile(r'새\s*(?:질문|사업)|다른\s*(?:정책|사업)|처음부터')
EQUAL_LOAD = re.compile(r'(?:전\s*업소|전\s*점포|모든\s*(?:업소|세탁소|점포)|점포별|업소별).{0,15}(?:잠재\s*배출|방출\s*잠재량).{0,8}(?:같|동일)')
HALF = re.compile(r'(?:점주|업소|세탁소)\s*(?:의\s*)?절반|(?:절반|50\s*%)\s*(?:의\s*)?(?:점주|업소|세탁소)')


def opening(text):
    if not TOPIC.search(text):
        return False
    if re.search(r'물질\s*수지|용제.{0,12}(?:투입량|사용량|구매량|함유량)|함유\s*VOC', text, re.I):
        return True
    return any(pattern.search(text) for _, pattern in MODE)


def _value(raw):
    return number_value(raw.replace('−', '-'))


def short_reply(text, field):
    if field not in SPECS:
        return None
    unit = UNITS[SPECS[field][1]]
    match = re.fullmatch(rf'\s*{VALUE}\s*(?:{unit}){END}\s*', text, re.I)
    return _value(match['num']) if match else None


def extract(text, pending=None, previous=None):
    candidates = {}

    def add(key, value, raw):
        if key in candidates and candidates[key]['value'] != value:
            raise ValueError(f'{SPECS[key][0]} 값이 둘 이상입니다. 적용할 하나를 알려주세요.')
        label = SPECS[key][0] if key in SPECS else {'mode': '검토 항목', 'half_sites': '회수기 가동 업소 절반'}[key]
        candidates[key] = dict(key=key, label=label, value=value, quote=raw.strip())

    if (value := short_reply(text, pending)) is not None:
        add(pending, value, text)
        return candidates
    # An explicit material request takes precedence over the default mode.
    for mode, pattern in MODE:
        if match := pattern.search(text):
            add('mode', mode, match[0])
            break
    else:
        if match := re.search(r'물질\s*수지|함유\s*VOC\s*비교', text, re.I):
            add('mode', 'material', match[0])
    for key, matcher in MATCHERS.items():
        for match in matcher.finditer(text):
            if not AMBIGUOUS.match(text[match.end():]):
                add(key, _value(match['num']), match[0])
    if match := ANNUAL_COST.search(text):
        if not AMBIGUOUS.match(text[match.end():]):
            add('annual_operation', _value(match['num']), match[0])
    if match := PAIR.search(text):
        lead = text[max(0, match.start()-30):match.start()]
        mode = candidates.get('mode', {}).get('value') or (previous or {}).get('mode')
        purchased = mode == 'evidence' or '구매량' in lead
        suffix = '_purchase_l' if purchased else '_l'
        role = PAIR_FIELD.search(lead) if previous and PAIR_EDIT.match(text[match.end():]) else None
        if role:
            key = ('base' if role[1] in ('기존','기준') else 'policy')+suffix
            if previous.get(key) not in (None, _value(match['a'])):
                raise ValueError(f'{SPECS[key][0]}의 현재 적용값과 다릅니다. 바꿀 값만 다시 알려주세요.')
            add(key, _value(match['b']), lead[role.start():]+match[0])
        elif previous and any(arm+suffix in previous for arm in ('base','policy')) and PAIR_EDIT.match(text[match.end():]):
            raise ValueError('기준 용제량과 대안 용제량 중 어느 쪽을 바꿀까요? 항목과 새 값을 함께 알려주세요.')
        else:
            add('base'+suffix, _value(match['a']), match[0])
            add('policy'+suffix, _value(match['b']), match[0])
    if match := COMMON.search(text):
        add('base_content', _value(match['num']), match[0])
        add('policy_content', _value(match['num']), match[0])
    if match := HALF.search(text):
        add('half_sites', True, match[0])
    if (previous and previous.get('half_sites') or 'half_sites' in candidates) and 'working_share' not in candidates:
        if match := EQUAL_LOAD.search(text):
            # Equal shares follow only from explicitly equal potential emissions.
            add('working_share', 50, match[0])
    return candidates
