"""Bind Korean process-ledger terms to one side and a verified unit."""

import re

from clicomap.planning.solvent_balance import INPUTS, SIDES

from .extraction_grounding import MONEY_NUM, number_value


NUMBER = rf'(?P<value>{MONEY_NUM})'
SEP = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
ANNUAL = r'(?:(?P<year>연간|연평균|연|1년\s*기준)\s*)?'
BEFORE = r'(?:(?P<label_year>연간|연평균|1년\s*기준)\s*)?'
YEAR_UNIT = r'(?:\s*/\s*(?P<denominator>년|연|yr))?(?!\s*/)'
MASS = r'(?P<unit>kg|㎏|킬로그램|t|톤|g|그램)(?![a-zA-Z])'
SIDE = re.compile(r'(?<![가-힣])(?:(?P<base>기존|기준|개방형|교체\s*전)|(?P<policy>대안|전환안|밀폐형|교체\s*후)|'
                  r'(?P<both>두\s*안(?:\s*모두)?|양쪽(?:\s*모두)?|공통))(?=$|\s|[,:：.()]|의|은|는|이|가)')
TOPIC = re.compile(r'(?:금속|부품)\s*(?:부품\s*)?(?:세척|세정|탈지)|(?:밀폐형|개방형)\s*(?:세척|세정)|'
                   r'용제\s*통.{0,30}(?:개방형|밀폐형)')
OTHER_SCOPE = re.compile(r'세탁(?:소|기|업)|드라이\s*클리닝|VOC\s*저감\s*지원\s*(?:사업|실적)', re.I)
FOLLOWUP = re.compile(r'세척|세정|용제|VOC|재고|신규\s*투입|반출|회수|재사용|재활용|장부|증발|기초|기말|'
                      r'개방형|밀폐형|기타\s*제거', re.I)
ACTIVITY = re.compile(r'세척\s*(?:당|건수)|(?:건|회)\s*당|/건')
LEDGER = re.compile(r'작업\s*일지|반출입\s*장부|장부|물질\s*수지')
REUSE = re.compile(r'내부\s*(?:회수|재사용)|재사용|다시\s*(?:쓰|사용)')
OUTSOURCE = re.compile(r'폐용제[^.!?\n]{0,45}(?:외부에?\s*(?:맡|위탁|보내)|위탁\s*처리|외부\s*처리)')
_NO = r'(?:0(?![\d.,])\s*(?:kg(?:\s*/\s*년)?|㎏)?|없(?:음|습니다|어요|다)|하지\s*않(?:음|습니다|아요))'
_COMPLEX = re.compile(r'\s*(?:~|∼|(?:이|가|은|는)?\s*(?:아니라|말고|대신)|(?:이상|이하|미만|초과)|에서\s*(?=\d))')
_ZERO_QUESTION = re.compile(r'\s*(?:하지|인지|인가요|일까요|이면|일\s*수|거나)')
_TYPED = re.compile(r"(?<![\d.])[-+]?\d[\d,.]*(?:\s*(?:만|천|백))?\s*(?:kg|㎏|킬로그램|t(?![A-Za-z])|톤|g(?![A-Za-z])|그램|L(?![A-Za-z])|ℓ|리터|%|퍼센트|건|회)", re.I)
_UNLABELED = re.compile(r'(?<![A-Za-z\d.])[-+]?\d+(?:[,.]\d+)*(?!\d|[,.]\d)')
_ONE_YEAR = re.compile(r'(?:연간\s*)?1\s*년(?:간|치|\s*기준)?')
_DECLARED_YEAR = re.compile(r'같은\s*(?:한|1)\s*년\s*(?:기준|장부)|(?:두\s*안|모두|양쪽|아래)\s*(?:(?:의|모두)\s*)?연간\s*기준|모든\s*유량은?\s*연간')
_AFTER_SIDE = re.compile(r'^\s*(?:(?:의|은|는|이|가|:|：)\s*)?')
BARE_VALUE = re.compile(rf'\s*{ANNUAL}{NUMBER}\s*(?:[a-zA-Z가-힣%ℓ㎏]{{1,8}})(?:\s*/\s*[a-zA-Z가-힣]{{1,5}})?\s*(?:입니다|이에요|예요|이요|요)?[.!]?\s*')

FLAGS = {'activity_requested': ('세척 건수·건당 투입 검토', ACTIVITY), 'reuse_requested': ('내부 재사용 구분', REUSE),
         'ledger_requested': ('장부·재고 기준 검토', LEDGER), 'outsourced': ('외부 처리 경계', OUTSOURCE)}
REPLAY = '현재 세척 용제 장부 조건으로 다시 계산해줘'


def label(key):
    side, _, field = key.partition('_')
    if side in SIDES and field in INPUTS:
        title, unit = INPUTS[field]
        return f'{SIDES[side]} {title}', unit
    return (FLAGS[key][0], '') if key in FLAGS else ('검토 지역', '')


def _annual(phrase, unit):
    return re.compile(rf'{BEFORE}(?:{phrase}){SEP}{ANNUAL}{NUMBER}\s*{unit}{YEAR_UNIT}', re.I)


def _value(phrase, unit):
    return re.compile(rf'(?:{phrase}){SEP}{NUMBER}\s*{unit}', re.I)


_PATTERNS = {
    'fresh_voc': _annual(r'(?:신규|외부)\s*VOC\s*(?:질량\s*)?(?:투입(?:량)?|구매(?:량)?|유입(?:량)?)', MASS),
    'fresh_kg': _annual(r'(?:신규|외부)\s*용제\s*(?:투입(?:량)?|구매(?:량)?|유입(?:량)?)|용제\s*(?:구매(?:량)?|외부\s*투입(?:량)?)', MASS),
    'fresh_l': _annual(r'(?:신규|외부)\s*용제\s*(?:투입(?:량)?|구매(?:량)?|유입(?:량)?|부피)|용제\s*(?:구매(?:량)?|외부\s*투입(?:량)?)', r'(?:L(?![A-Za-z])|ℓ|리터)'),
    'fresh_pct': _value(r'(?:신규\s*용제\s*)?VOC\s*(?:질량\s*(?:분율|비율)|함량|함유율)', r'(?:%|퍼센트)'),
    'fresh_g_l': _value(r'(?:신규\s*용제\s*)?VOC\s*(?:함량|함유량|농도)', r'g\s*/\s*(?:L(?![A-Za-z])|ℓ|리터)'),
    'jobs': _annual(r'세척\s*(?:건수|작업\s*건수|횟수)|세척', r'(?:건|회)'),
    'per_job_g': _value(r'(?:(?:세척\s*)?(?:1\s*)?(?:건|회)\s*당|세척\s*당)\s*(?:신규|외부)\s*VOC\s*(?:투입량?|질량)?',
                        rf'{MASS}(?:\s*/\s*(?:건|회))?(?!\s*/)'),
    'opening': _value(r'(?:기초|연초)\s*VOC\s*재고|(?:기초|연초)\s*재고\s*(?:중\s*)?VOC', MASS),
    'closing': _value(r'(?:기말|연말)\s*VOC\s*재고|(?:기말|연말)\s*재고\s*(?:중\s*)?VOC', MASS),
    'waste_kg': _annual(r'(?:외부\s*(?:반출|위탁)\s*)?폐용제\s*(?:총량|전체\s*질량|반출량|위탁량)|외부\s*반출\s*폐용제', MASS),
    'waste_pct': _value(r'(?:반출\s*)?폐용제\s*(?:중\s*)?VOC\s*(?:질량\s*(?:분율|비율)|함량|함유율)', r'(?:%|퍼센트)'),
    'waste_voc': _annual(r'(?:외부\s*(?:반출|위탁)\s*)?폐용제\s*(?:중\s*)?VOC\s*(?:질량|반출량)?', MASS),
    'other_voc': _annual(r'(?:기타\s*(?:반출|제거)(?:\s*[·/와및]\s*(?:반출|제거))?\s*VOC|제품\s*등\s*기타\s*반출·제거\s*VOC)', MASS),
    'reuse_kg': _annual(r'(?:내부|현장)\s*(?:회수(?:\s*후)?\s*)?재사용(?:한\s*용제|량)?|(?:내부|현장)\s*재이용(?:량)?', MASS),
}
_ZERO = {
    'stock_same': re.compile(r'(?:(?:기초[·/·와과]?\s*기말\s*)?(?:VOC\s*)?재고(?:\s*(?:변화|변동))?\s*(?:은|는|가)?\s*'
                             r'(?:동일|같(?:음|습니다|아요|다)|변화\s*없(?:음|습니다|어요|다))|재고\s*(?:변화|변동)\s*'+_NO+r')'),
    'other_voc': re.compile(r'기타\s*(?:반출|제거)(?:\s*(?:[·/,]|및|과|와)\s*(?:반출|제거))?\s*(?:VOC)?'+SEP+_NO, re.I),
    'waste_kg': re.compile(r'(?:외부\s*(?:반출|위탁)\s*)?폐용제\s*(?:발생|총량|반출|위탁)?'+SEP+_NO),
    'reuse_kg': re.compile(r'(?:내부|현장)\s*재사용(?:량)?'+SEP+_NO),
}
_ANNUAL_FIELDS = {'fresh_voc', 'fresh_kg', 'fresh_l', 'jobs', 'waste_kg', 'waste_voc', 'other_voc', 'reuse_kg'}
_MASS_SCALE = {'kg': 1, '㎏': 1, '킬로그램': 1, 't': 1000, '톤': 1000, 'g': .001, '그램': .001}


def numeric_template(key):
    title, unit = label(key)
    return f'{title} {{0:g}}{unit}'


def numeric_reply(text, key):
    if not key or key.partition('_')[2] not in INPUTS:
        return None
    field = key.partition('_')[2]
    if field=='stock_same':
        if _ZERO[field].fullmatch(text.strip().rstrip('.!')):
            return dict(key=key, label=label(key)[0], value=True, quote=text.strip())
        return None
    if field in ('waste_kg','other_voc','reuse_kg') and re.fullmatch(_NO+r'[.!]?',text.strip()):
        return dict(key=key, label=label(key)[0], value=0, quote=text.strip())
    unit = {
        'kg/년': rf'{MASS}{YEAR_UNIT}',
        'kg': MASS,
        'g/건': rf'{MASS}(?:\s*/\s*(?:건|회))?',
        'L/년': rf'(?:L|ℓ|리터){YEAR_UNIT}',
        'g/L': r'g\s*/\s*(?:L|ℓ|리터)',
        '%': r'(?:%|퍼센트)',
        '건/년': rf'(?:건|회){YEAR_UNIT}',
    }[INPUTS[field][1]]
    raw = re.fullmatch(rf'\s*{ANNUAL}{NUMBER}\s*{unit}\s*(?:입니다|이에요|예요|이요|요)?[.!]?\s*', text, re.I)
    if not raw:
        return None
    value = number_value(raw['value'])
    if mass := raw.groupdict().get('unit'):
        value *= _MASS_SCALE[mass.lower()] * (1000 if field == 'per_job_g' else 1)
    return dict(key=key, label=label(key)[0], value=value, quote=raw[0].strip())


def extract(text, *, confirmed_field=None):
    if reply := numeric_reply(text, confirmed_field):
        return {confirmed_field: reply}
    pending, used = {}, []
    markers = list(SIDE.finditer(text))
    sections = [(None, 0, markers[0].start() if markers else len(text))]
    sections.extend((marker.lastgroup, marker.end(), markers[i+1].start() if i+1 < len(markers) else len(text))
                    for i, marker in enumerate(markers))
    declared_year = bool(_DECLARED_YEAR.search(text))

    def keep(side, field, value, raw, begin):
        raw_start, raw_end = begin+raw.start(), begin+raw.end()
        used.append((raw_start, raw_end))
        if side is None and confirmed_field and confirmed_field.partition('_')[2]==field:
            side = confirmed_field.partition('_')[0]
        if side is None:
            raise ValueError(f'{INPUTS[field][0]}에 기존 개방형·대안 밀폐형 중 해당하는 안을 붙여 주세요.')
        for choice in SIDES if side == 'both' else (side,):
            key = f'{choice}_{field}'
            if key in pending and pending[key]['value'] != value:
                raise ValueError(label(key)[0]+' 값이 둘 이상입니다. 적용할 값 하나만 알려주세요.')
            pending[key] = dict(key=key, label=label(key)[0], value=value, quote=raw[0].strip())

    for side, begin, end in sections:
        begin += _AFTER_SIDE.match(text[begin:end]).end()
        segment = text[begin:end]
        # Match more specific streams first. A shorter generic VOC percentage cannot consume a waste-solvent entry.
        matches = [(raw, key) for key, pattern in _PATTERNS.items() for raw in pattern.finditer(segment)]
        matches.extend((raw, key) for key, pattern in _ZERO.items() for raw in pattern.finditer(segment))
        occupied = []
        for raw, key in sorted(matches, key=lambda item: (item[0].start(), -len(item[0][0]))):
            if any(raw.start() < b and raw.end() > a for a,b in occupied):
                continue
            if _COMPLEX.match(segment, raw.end()) or 'value' not in raw.groupdict() and _ZERO_QUESTION.match(segment, raw.end()):
                raise ValueError('범위나 이전 값과 새 값이 함께 적혀 있습니다. 각 항목에 적용할 값 하나씩 알려주세요.')
            groups = raw.groupdict()
            if 'value' in groups:
                scoped = side is None and confirmed_field and confirmed_field.partition('_')[2]==key
                if key in _ANNUAL_FIELDS and not (scoped or declared_year or groups.get('label_year') or groups.get('year') or groups.get('denominator')):
                    raise ValueError(INPUTS[key][0]+'에 연간 기준(예: kg/년, 건/년)을 명시해 주세요.')
                value = number_value(groups['value'])
                if unit := groups.get('unit'):
                    value *= _MASS_SCALE[unit.lower()] * (1000 if key == 'per_job_g' else 1)
            else:
                value = True if key == 'stock_same' else 0
            keep(side, key, value, raw, begin)
            occupied.append(raw.span())
    for raw in _TYPED.finditer(text):
        if not any(a <= raw.start() and raw.end() <= b for a,b in used):
            raise ValueError('단위가 붙은 값의 항목을 확인해 주세요. 기존·대안을 나눠 신규 VOC, 재고, 반출량이나 세척 건수를 적어 주세요.')
    covered = used + [match.span() for match in _ONE_YEAR.finditer(text)]
    for raw in _UNLABELED.finditer(text):
        if not any(a <= raw.start() and raw.end() <= b for a,b in covered):
            raise ValueError('새로 적용할 숫자에 항목명과 단위를 붙여 주세요.')
    for key, (title, pattern) in FLAGS.items():
        if raw := pattern.search(text):
            pending[key] = dict(key=key, label=title, value=True, quote=raw[0])
    return pending
