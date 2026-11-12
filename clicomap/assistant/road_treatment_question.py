"""Route explicitly stated road treatment alternatives and follow-up conditions."""
from copy import deepcopy
import re

from clicomap.planning.road_treatment import SPECIES
from clicomap.reporting.road_treatment import KIND, build

from .conversation_state import archive_result
from .extraction_grounding import NUM, find_money, number_value
from .region_intake import resolve


TREATMENT = re.compile(r'먼지\s*(?:저감|억제)제|비산먼지\s*억제제|방진\s*약제|(?:도로|노면).{0,25}약제')
DISTANCE = rf'({NUM})\s*(?:km|킬로미터)'
COUNT_WORDS = {'한': 1, '두': 2, '세': 3, '네': 4}
OPTION = re.compile(rf'(?:([AB])\s*안\s*(?:은|는|[:：])?\s*)?(?:(같은)\s*(?:구간\s*)?)?{DISTANCE}\s*(?:를|을|씩)?\s*'
                    rf'({NUM}|한|두|세|네)\s*(?:번|회)', re.I)
TOTAL = re.compile(rf'도로\s*(?:전체|연장|총)?\s*{DISTANCE}|전체\s*(?:도로\s*)?{DISTANCE}', re.I)
DURATION = re.compile(r'(?:약제|살포\s*효과|유효\s*기간|지속\s*기간)[^,.!?;\n]{0,24}?(?<![\d.\-])(-?\d+)\s*일(?!\s*차)')
DATE_LIST = re.compile(r'([AB])\s*안\s*(?:살포\s*)?(?:일정|시행일)?\s*(?:은|는|[:：])?\s*'
                       r'((?:-?\d+\s*(?:일차)?\s*(?:[,，·]|와|과|및)\s*)*-?\d+\s*일차)', re.I)
SEGMENTS = re.compile(r'([AB])\s*안\s*(?:은|는)?\s*(같은|(?:서로\s*)?겹치지\s*않는|서로\s*다른|다른)\s*구간', re.I)
ONLY_OBSERVED = re.compile(r'실측(?:\s*(?:치|값|자료))?\s*만|가정(?:을|은)?\s*(?:빼|제외)')
ALLOW_ASSUMPTIONS = re.compile(r'가정(?:을|으로)?\s*(?:다시|적용|허용|사용)')
EFFECT_FIELDS = tuple(species+suffix for species in SPECIES for suffix in ('_baseline', '_reduction'))


def _single(values, label):
    distinct = set(values)
    if len(distinct) > 1:
        raise ValueError(label+'에 서로 다른 값이 있습니다. 사용할 값을 하나로 알려주세요.')
    return next(iter(distinct), None)


def _numbers(text, pattern, label):
    return _single((number_value(match[1]) for match in re.finditer(pattern, text, re.I)), label)


def _updates(text, previous, matches):
    fields = deepcopy(previous)
    totals = [number_value(match[1] or match[2]) for match in TOTAL.finditer(text)]
    total = _single(totals, '대상 도로 길이')
    if total is not None:
        fields['total_km'] = total
    if len(matches) > 2 or len(matches) == 1 and not matches[0][1]:
        raise ValueError('어느 대안인지 명확히 적어주세요. 예를 들어 “A안 4km 3회, B안 12km 1회”입니다.')
    if len(matches) == 2 and matches[0][1] and matches[1][1] and matches[0][1].upper() == matches[1][1].upper():
        raise ValueError('두 대안을 각각 A안과 B안으로 구분해 주세요.')
    for index, match in enumerate(matches):
        role, same, distance, count = match.groups()
        other = matches[1-index][1] if len(matches) == 2 else None
        role = role.upper() if role else ({'A': 'B', 'B': 'A'}[other.upper()] if other else 'AB'[index])
        visits = COUNT_WORDS.get(count)
        if visits is None:
            visits = number_value(count)
            if not visits.is_integer():
                raise ValueError('살포 횟수는 정수로 알려주세요.')
            visits = int(visits)
        before = fields.get(role, {})
        fields[role] = {**before, 'km': number_value(distance), 'visits': visits}
        if same:
            fields[role]['segment_relation'] = 'same'
        if visits != before.get('visits'):
            fields[role].pop('days', None)
    duration = _single((int(match[1]) for match in DURATION.finditer(text)), '유효 기간')
    if re.search(r'(?:\d+\s*일|\d+\s*%)\s*(?:이|가|은|는)?\s*(?:에서|아니라|말고|대신)', text):
        raise ValueError('바꿀 유효 기간 또는 저감률의 새 값만 알려주세요.')
    if duration is None and re.search(r'(?:약제|살포\s*효과|유효\s*기간).{0,12}이틀', text):
        duration = 2
    if duration is not None:
        fields['duration'] = duration
    for role in ('A', 'B'):
        days = _single((tuple(map(int, re.findall(r'-?\d+', match[2]))) for match in DATE_LIST.finditer(text)
                        if match[1].upper() == role), role+'안 일정')
        relation = _single(('same' if match[2] == '같은' else 'disjoint' if '겹치지' in match[2] else 'unknown'
                            for match in SEGMENTS.finditer(text) if match[1].upper() == role), role+'안 구간')
        if days is not None:
            fields.setdefault(role, {})['days'] = list(days)
        if relation is not None:
            fields.setdefault(role, {})['segment_relation'] = None if relation == 'unknown' else relation
    if re.search(r'[AB]\s*안[^,.;\n]{0,12}(?:km\s*당|(?:회|살포)\s*당|PM\s*(?:10|2\.5)\s*(?:기준\s*배출|저감률|감축률))', text, re.I):
        raise ValueError('이 비교에서는 두 안에 공통인 단가·기준 배출량·저감률을 사용합니다. 공통 적용할 값이 있는지 알려주세요.')
    for key, pattern in (('per_km_krw', r'(?:km|킬로미터)\s*당\s*(?:살포비|처리비)'),
                         ('per_visit_krw', r'(?:회|살포)\s*당\s*(?:별도\s*)?출동비')):
        amount = _single((found for occurrence in re.finditer(pattern, text, re.I)
                          if (found := find_money(text[occurrence.start():], pattern)) is not None), key)
        if amount is not None:
            fields[key] = round(amount * 1_000_000, 6)
    for species, name in zip(SPECIES, (r'PM\s*10', r'PM\s*2\.5')):
        prefix = name + r'\s*'
        baseline = _numbers(text, prefix+rf'기준\s*배출(?:량)?\s*(?:은|는|[:：])?\s*({NUM})\s*kg\s*/\s*km\s*/\s*일', species+' 기준 배출량')
        rate = _numbers(text, prefix+rf'(?:저감|감축)률\s*(?:은|는|을|를|[:：])?\s*({NUM})\s*%', species+' 저감률')
        if baseline is not None:
            fields[species+'_baseline'] = baseline
        if rate is not None:
            fields[species+'_reduction'] = rate
    if ONLY_OBSERVED.search(text):
        fields['observed_only'] = True
    elif ALLOW_ASSUMPTIONS.search(text):
        fields.pop('observed_only', None)
    if fields.get('observed_only'):
        for key in ('duration', *EFFECT_FIELDS):
            fields.pop(key, None)
    return fields


def try_respond(previous, text, regions):
    previous = previous or {}
    active = previous.get('route') == KIND and not re.search(r'새\s*질문|처음부터', text)
    matches = list(OPTION.finditer(text))
    named_plan = any(match[1] for match in matches)
    initial = TREATMENT.search(text) and re.search(r'도로|노면', text) and len(matches) >= 2
    update = named_plan or TOTAL.search(text) or DURATION.search(text) or DATE_LIST.search(text) or SEGMENTS.search(text) or ONLY_OBSERVED.search(text) or ALLOW_ASSUMPTIONS.search(text) or re.search(
        r'약제.{0,12}이틀|(?:km|킬로미터)\s*당\s*(?:살포비|처리비)|(?:회|살포)\s*당\s*(?:별도\s*)?출동비|PM\s*(?:10|2\.5)\s*(?:기준\s*배출|저감률|감축률)', text, re.I)
    if not (initial or active and update):
        return None
    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    retained = previous.get('fields', {}) if active else {}
    state = new_state()
    state.update(route=KIND, fields=deepcopy(retained), revision=saved['revision']+1, history=saved['history'],
                 question=((saved['question']+'\n' if retained else '')+text)[-4000:],
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])

    def answer(message, pending=False):
        if pending:
            state['clarification'] = dict(prompt=message, choices=[], reason='사용자가 지정한 범위와 단위에서 계산합니다.')
        state['messages'].append(dict(role='assistant', content=message))
        return state

    region, issue = resolve(text, regions)
    try:
        fields = _updates(text, retained, matches)
        if region:
            if retained.get('region') and retained['region'] != region:
                for key in ('per_km_krw', 'per_visit_krw', *EFFECT_FIELDS):
                    if fields.get(key) == retained.get(key):
                        fields.pop(key, None)
            fields.update(region=region, region_name=next(row['name'] for row in regions if row['code'] == region))
        missing = [label for key, label in (('total_km', '대상 도로 전체 길이(km)'), ('A', 'A안의 회당 거리와 횟수'),
                                            ('B', 'B안의 회당 거리와 횟수')) if key not in fields]
        if missing:
            state['fields'] = fields
            return answer(' · '.join(missing)+'을 알려주세요.', pending=True)
        if issue:
            return answer(str(issue), pending=True)
        result = build(fields, state['question'])
    except (ValueError, KeyError) as error:
        return answer(str(error) if isinstance(error, ValueError) else '두 안의 회당 거리(km)와 횟수를 확인해 주세요.', pending=True)
    state.update(fields=fields, result=result)
    return answer(result['summary'])
