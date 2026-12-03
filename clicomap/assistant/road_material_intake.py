"""Literal material inputs and repeat intervals for road treatment questions."""

import re

from .extraction_grounding import MONEY_NUM, NUM, number_value


MATERIAL_TOPIC = re.compile(r'도로\s*(?:면적|폭|너비)|살포\s*(?:면적|폭|너비|용량|량)|(?:제품|재료|약품|약제)\s*(?:단가|비용|비)|'
                            r'(?:면적당|제곱미터당)\s*(?:약품|약제)|(?:m²|m2|㎡|제곱미터|리터|L)\s*당', re.I)
INTERVAL_TOPIC = re.compile(r'(?:살포|반복)\s*(?:주기|간격)|\d+\s*일\s*(?:간격|마다)')
MATERIAL_ORDER = ('약품비는 ① 회당 살포 거리(km) × 1,000 × 실제 살포 폭(m)으로 면적을 구하고, '
                  '② 면적 × m²당 약품량 × 살포 횟수로 사용량을 구한 뒤, ③ 리터당 단가를 곱합니다. '
                  '첫 살포일과 간격은 이후 살포일을 정합니다. 횟수가 같으면 일정이 달라도 약품비는 같고, '
                  '약효가 겹치는 날짜에 따라 유효 거리·일은 달라질 수 있습니다.')

_PARTICLE = r'\s*(?:은|는|이|가|을|를|[:：=])?\s*'
_LITRE = r'(?:L(?![A-Za-z])|ℓ|리터)'
_SQUARE_M = r'(?:m²|m2|㎡|제곱미터)'
_WIDTH = r'(?:실제\s*)?(?:살포\s*(?:폭|너비)|처리\s*폭|도로\s*(?:폭|너비))'
_DOSE = r'(?:(?:면적당\s*)?(?:약품|약제)\s*)?(?:살포량|사용량|투입량)'
_PRICE = r'(?:약품|약제|재료|제품)\s*(?:단가|가격)'
_SCOPE_WORD = r'(?P<scope>제외|미포함|포함하지\s*않|별도|포함)(?!\s*(?:인지|여부|됐는지|되는지|되나요))'
_SCOPE = re.compile(r'(?:km\s*당\s*)?(?:작업비|살포비|처리비)\s*(?:에는|에|는|은)?\s*약품비\s*(?:가|는|를|는)?\s*' + _SCOPE_WORD, re.I)
_OPTION_SECTION = re.compile(r'\b([AB])\s*안(?P<section>[^\n;!?]*?)(?=\b[AB]\s*안|(?<!\d)\.|\.(?!\d)|[\n;!?]|$)', re.I)
_INTERVAL = re.compile(r'(?<![\d.-])(-?\d+)\s*일\s*(?:간격|마다)')
_START_DAY = re.compile(r'(?<![\d.-])(-?\d+)\s*일\s*차\s*(?:에\s*)?(?:시작|부터)')
_AREA = re.compile(rf'(?:회\s*당|한\s*번에|1\s*회(?:당)?|매회)\s*(?:실제\s*)?살포\s*면적{_PARTICLE}({NUM})\s*{_SQUARE_M}', re.I)


def material_updates(text, use):
    """Pass exact text and normalized quantities to the common input audit."""
    patterns = {
        'spray_width_m': (rf'{_WIDTH}{_PARTICLE}({NUM})\s*(?:m(?![A-Za-z0-9²³])|미터)',),
        'dose_l_m2': (rf'{_DOSE}{_PARTICLE}({NUM})\s*{_LITRE}\s*/\s*{_SQUARE_M}',
                      rf'{_SQUARE_M}\s*당\s*(?:{_DOSE}{_PARTICLE})?({NUM})\s*{_LITRE}'),
        'price_krw_l': (rf'{_PRICE}{_PARTICLE}({MONEY_NUM})\s*원\s*/\s*{_LITRE}',
                        rf'{_LITRE}\s*당\s*(?:{_PRICE}{_PARTICLE})?({MONEY_NUM})\s*원'),
    }
    labels = {'spray_width_m': _WIDTH, 'dose_l_m2': _DOSE, 'price_krw_l': _PRICE}
    units = {'spray_width_m': 'm', 'dose_l_m2': 'L/m²', 'price_krw_l': '원/L'}
    for field, choices in patterns.items():
        found = []
        for pattern in choices:
            for match in re.finditer(pattern, text, re.I):
                if re.match(r'\s*(?:에서|말고|아니라|이상|이하|사이|~|부터)', text[match.end():]):
                    raise ValueError('실제 살포 폭·면적당 약품량·약품 단가는 이번 계산에 적용할 값 하나씩 알려주세요.')
                found.append((number_value(match[1]), match[0]))
        use(field, found)
        if not found and re.search(rf'{labels[field]}{_PARTICLE}(?:-?\d)', text, re.I):
            raise ValueError(f'새 {units[field]} 단위의 값을 확인해 주세요. 지금 입력으로 기존 값을 덮어쓰지 않았습니다.')
    use('distance_includes_material', ((match['scope'] == '포함', match[0]) for match in _SCOPE.finditer(text)))
    area_spans = []
    for role in 'AB':
        proposals = []
        for section in _OPTION_SECTION.finditer(text):
            if section[1].upper() != role:
                continue
            for match in _AREA.finditer(section['section']):
                if re.match(r'\s*(?:이상|이하|~|에서|말고|사이)', section['section'][match.end():]):
                    raise ValueError(role+'안의 회당 적용 면적을 하나 알려주세요.')
                proposals.append((number_value(match[1]), section[0].strip(' ,')))
                area_spans.append(section.start('section') + match.start())
        use(role+'.area_m2_per_visit', proposals)
    if any(match.start() not in area_spans for match in _AREA.finditer(text)):
        raise ValueError('직접 입력한 회당 살포 면적이 어느 안에 해당하는지 알려주세요.')


def schedule_rules(text, fields, put):
    """Generate dates later, using only an explicit first day and interval."""
    consumed = []
    seen = set()
    for section in _OPTION_SECTION.finditer(text):
        role = section[1].upper()
        intervals = list(_INTERVAL.finditer(section['section']))
        if not intervals:
            continue
        if role in seen or len(intervals) != 1:
            raise ValueError(role+'안에서 적용할 반복 간격을 하나 알려주세요.')
        seen.add(role)
        prior = fields.setdefault(role, {})
        start = _START_DAY.search(section['section'])
        if start:
            first_day = int(start[1])
            offset = section.start('section')
            consumed.append((offset + start.start(), offset + start.end()))
        elif prior.get('schedule_rule'):
            first_day = prior['schedule_rule']['start_day']
        elif prior.get('days'):
            first_day = min(prior['days'])
        else:
            raise ValueError(role+'안의 첫 살포 일차도 알려주세요. 예: '+role+'안 1일차 시작, 3일 간격.')
        interval = intervals[0]
        offset = section.start('section')
        consumed.append((offset + interval.start(), offset + interval.end()))
        prior.pop('days', None)
        put(role+'.schedule_rule', {'start_day': first_day, 'interval_days': int(interval[1])}, section[0].strip(' ,'))
    if any(not any(a <= match.start() and match.end() <= b for a, b in consumed) for match in _INTERVAL.finditer(text)):
        raise ValueError('반복 간격이 어느 대안인지 알려주세요. 예: A안 1일차 시작, 3일 간격.')
    return consumed
