"""Route explicitly stated road treatment alternatives and follow-up conditions."""
from copy import deepcopy
import re

from clicomap.planning.road_treatment import SPECIES
from clicomap.planning.road_treatment_cost import MATERIAL_FIELDS, MATERIAL_INPUTS, material_inputs
from clicomap.planning.road_treatment_reference import PRICE_REFERENCE_ID, REFERENCE_ID
from clicomap.reporting.road_treatment import KIND, build

from .conversation_state import archive_result
from .extraction_grounding import MONEY_NUM, NUM, find_money, number_value
from .region_intake import resolve
from .road_material_intake import INTERVAL_TOPIC, MATERIAL_ORDER, MATERIAL_TOPIC, material_updates, schedule_rules


TREATMENT = re.compile(r'먼지\s*(?:저감|억제)제|비산먼지\s*억제제|방진\s*약제|(?:도로|노면).{0,25}약제')
DISTANCE = rf'({NUM})\s*(?:km|킬로미터)'
COUNT_WORDS = {'한': 1, '두': 2, '세': 3, '네': 4}
OPTION = re.compile(rf'(?:([AB])\s*안\s*(?:은|는|[:：])?\s*)?(?:(같은)\s*(?:구간\s*)?)?{DISTANCE}\s*(?:를|을|씩)?\s*'
                    rf'({NUM}|한|두|세|네)\s*(?:번|회)', re.I)
TOTAL = re.compile(rf'도로\s*(?:전체|연장|총)?\s*{DISTANCE}|전체\s*(?:도로\s*)?{DISTANCE}', re.I)
DURATION = re.compile(r'(?:약제|살포\s*효과|유효\s*기간|지속\s*기간)[^,.!?;\n]{0,24}?(?<![\d.\-])(-?\d+)\s*일(?!\s*차)')
RELATION = r'(?:같은|(?:서로\s*)?겹치지\s*않는|서로\s*다른|다른)\s*구간'
DATE_LIST = re.compile(r'(?P<role>[AB])\s*안\s*(?:은|는)?\s*'
                       rf'(?:(?P<relation>{RELATION})\s*(?:에서|에|을|를)?\s*)?'
                       r'(?:살포\s*)?(?:일정|시행일)?\s*(?:은|는|[:：])?\s*'
                       r'(?P<days>(?:-?\d+\s*(?:일\s*차)?\s*(?:[,，·]|와|과|및)\s*)*-?\d+\s*일\s*차)', re.I)
SEGMENTS = re.compile(rf'([AB])\s*안\s*(?:은|는)?\s*({RELATION})', re.I)
DAY_TOKEN = re.compile(r'-?\d+\s*일\s*차')
ONLY_OBSERVED = re.compile(r'실측(?:\s*(?:치|값|자료))?\s*만|가정(?:을|은)?\s*(?:빼|제외)')
ALLOW_ASSUMPTIONS = re.compile(r'가정(?:을|으로)?\s*(?:다시|적용|허용|사용)')
REFERENCE_REQUEST = re.compile(r'(?:염화\s*칼슘|CaCl[2₂])\s*(?:의\s*)?(?:국내\s*)?(?:포장도로\s*)?(?:실증|연구)\s*(?:공개\s*)?(?:참고값|참고치|기준)', re.I)
REFERENCE_SKIP = re.compile(r'가져오지|사용하지|적용하지|(?:참고값|참고치|기준)(?:을|은)?\s*(?:빼|제외)|CMA|염화\s*마그네슘|비포장', re.I)
PRICE_REQUEST = re.compile(r'(?:약품\s*(?:비|단가)|자재\s*(?:비|단가)|염화칼슘\s*(?:가격|값|단가)).{0,18}'
                           r'(?:공개\s*(?:조달|단가|자료|참고값|참고치)|구리시\s*(?:납품|구매|지급|계약))', re.I)
EFFECT_FIELDS = tuple(species+suffix for species in SPECIES for suffix in ('_baseline', '_reduction'))
LABELS = {'total_km': '도로 전체 길이(km)', 'duration': '회당 유효 기간(일)',
          'per_km_krw': '거리당 살포비(원/km)', 'per_visit_krw': '별도 출동비(원/회)',
          'observed_only': '실측만 사용', 'treatment_reference': '국내 염화칼슘 실증 참고값',
          'treatment_price_reference': '구리시 공개 납품 단가로 예비 계산'}
LABELS.update({key: f'{label}({unit})' for key, (label, unit, _) in MATERIAL_INPUTS.items()})
LABELS['distance_includes_material'] = 'km당 작업비에 약품비 포함'
for _option in 'AB':
    LABELS.update({f'{_option}.km': f'{_option}안 회당 거리(km)', f'{_option}.visits': f'{_option}안 살포 횟수',
                   f'{_option}.days': f'{_option}안 살포 일차', f'{_option}.segment_relation': f'{_option}안 구간 중복',
                   f'{_option}.schedule_rule': f'{_option}안 반복 일정', f'{_option}.area_m2_per_visit': f'{_option}안 회당 살포 면적(m²)'})
for _species in SPECIES:
    LABELS[_species+'_baseline'] = _species+' 기준 배출(kg/km/일)'
    LABELS[_species+'_reduction'] = _species+' 저감률(%)'


def _single(values, label):
    distinct = set(values)
    if len(distinct) > 1:
        raise ValueError(label+'에 서로 다른 값이 있습니다. 사용할 값을 하나로 알려주세요.')
    return next(iter(distinct), None)


def _updates(text, previous, matches, reference):
    fields = deepcopy(previous)
    source = {}

    def put(key, value, quote):
        if key.startswith(('A.', 'B.')):
            fields.setdefault(key[0], {})[key[2:]] = value
        else:
            fields[key] = value
        source[key] = dict(key=key, label=LABELS[key], value=value, quote=quote)

    def use(key, proposals):
        items = list(proposals)
        if items:
            value = _single((value for value, _ in items), LABELS[key])
            put(key, list(value) if isinstance(value, tuple) else value, items[0][1])

    use('total_km', ((number_value(match[1] or match[2]), match[0]) for match in TOTAL.finditer(text)))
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
        before = fields.get(role, {}).get('visits')
        length = number_value(distance)
        if fields.get(role, {}).get('km') != length:
            fields.get(role, {}).pop('area_m2_per_visit', None)
        put(role+'.km', length, match[0])
        put(role+'.visits', visits, match[0])
        if same:
            put(role+'.segment_relation', 'same', match[0])
        if visits != before:
            fields[role].pop('days', None)
    if re.search(r'(?:\d+\s*일|\d+\s*%)\s*(?:이|가|은|는)?\s*(?:에서|아니라|말고|대신)', text):
        raise ValueError('바꿀 유효 기간 또는 저감률의 새 값만 알려주세요.')
    use('duration', ((int(match[1]), match[0]) for match in DURATION.finditer(text)))
    if 'duration' not in source and (two_days := re.search(r'(?:약제|살포\s*효과|유효\s*기간).{0,12}이틀', text)):
        put('duration', 2, two_days[0])
    recurring_spans = schedule_rules(text, fields, put)
    schedules = [match for match in DATE_LIST.finditer(text)
                 if not any(a <= match.start('days') < b for a, b in recurring_spans)]
    known_days = recurring_spans + [match.span('days') for match in schedules]
    if any(not any(a <= day.start() and day.end() <= b for a, b in known_days)
           for day in DAY_TOKEN.finditer(text)):
        raise ValueError('살포일은 A안·B안별로 모두 적어 주세요. 예: A안 같은 구간 1일차, 3일차, 5일차. B안 1일차.')
    for role in ('A', 'B'):
        explicit = [match for match in schedules if match['role'].upper() == role]
        if explicit and role+'.schedule_rule' in source:
            raise ValueError(role+'안의 직접 지정 날짜와 반복 간격 중 한 방식을 선택해 주세요.')
        use(role+'.days', ((tuple(map(int, re.findall(r'-?\d+', match['days']))), match[0])
                           for match in explicit))
        if explicit:
            fields[role].pop('schedule_rule', None)
        use(role+'.segment_relation', ((('same' if match[2].startswith('같은') else
                                         'disjoint' if '겹치지' in match[2] else None), match[0])
                                       for match in SEGMENTS.finditer(text) if match[1].upper() == role))
    if MATERIAL_TOPIC.search(text) or MATERIAL_FIELDS.intersection(fields):
        material_updates(text, use)
        fields['material_requested'] = True
    if re.search(r'[AB]\s*안[^,.;\n]{0,12}(?:km\s*당|(?:회|살포)\s*당\s*(?:별도\s*)?출동비|'
                 r'PM\s*(?:10|2\.5)\s*(?:기준\s*배출|저감률|감축률)|살포\s*폭|약품\s*단가)', text, re.I):
        raise ValueError('이 비교에서는 두 안에 공통인 단가·기준 배출량·저감률을 사용합니다. 공통 적용할 값이 있는지 알려주세요.')
    for key, pattern in (('per_km_krw', r'(?:[kK][mM]|킬로미터)\s*당\s*(?:살포비|처리비|작업비)'),
                         ('per_visit_krw', r'(?:회|살포)\s*당\s*(?:별도\s*)?출동비')):
        pattern += r'\s*(?:을|를)?'
        amount = rf'{MONEY_NUM}\s*(?:원|억(?![\d만천백십]))'
        correction = r'(?:에서|(?:이|가|은|는)?\s*(?:아니라|말고|대신))'
        money = re.compile(pattern + rf'\s*(?:(?:은|이|을|는|:|=|만|딱|총|약|정확히)\s*)*{amount}'
                           rf'(?:\s*{correction}\s*{amount}\s*(?:으로|로)?)?')
        proposals = []
        for match in money.finditer(text):
            if re.match(r'\s*(?:이하|이상|까지|미만|초과|'+correction+r')', text[match.end():]):
                raise ValueError(LABELS[key]+'의 최종 적용 금액을 하나 알려주세요.')
            if (value := find_money(match[0], pattern)) is not None:
                proposals.append((round(value * 1_000_000, 6), match[0]))
        use(key, proposals)
        if key not in source and re.search(pattern, text, re.I) and not (
                key == 'per_km_krw' and 'distance_includes_material' in source):
            raise ValueError(LABELS[key]+'을 원 단위로 알려주세요.')
    for species, name in zip(SPECIES, (r'PM\s*10', r'PM\s*2\.5')):
        prefix = name + r'\s*'
        for suffix, pattern in (
                ('_baseline', rf'기준\s*배출(?:량)?\s*(?:은|는|[:：])?\s*({NUM})\s*kg\s*/\s*km\s*/\s*일'),
                ('_reduction', rf'(?:저감|감축)률\s*(?:은|는|을|를|[:：])?\s*({NUM})\s*%')):
            use(species+suffix, ((number_value(match[1]), match[0]) for match in re.finditer(prefix+pattern, text, re.I)))
    if observed := ONLY_OBSERVED.search(text):
        if reference and not REFERENCE_SKIP.search(text):
            raise ValueError('실측만 쓸지, 염화칼슘 실증 참고값으로 예비 계산할지 알려주세요.')
        put('observed_only', True, observed[0])
    elif assumptions := ALLOW_ASSUMPTIONS.search(text):
        put('observed_only', False, assumptions[0])
        fields.pop('observed_only', None)
    elif reference and not REFERENCE_SKIP.search(text):
        fields.pop('observed_only', None)
    if fields.get('observed_only'):
        if source.keys() & {'duration', *EFFECT_FIELDS}:
            raise ValueError('실측만 볼지, 입력한 약효·감축 가정을 적용할지 알려주세요.')
        for key in ('duration', *EFFECT_FIELDS):
            fields.pop(key, None)
    if fields.get('observed_only') or REFERENCE_SKIP.search(text):
        fields.pop('treatment_reference', None)
        fields.pop('treatment_price_reference', None)
    elif reference:
        put('treatment_reference', REFERENCE_ID, reference[0])
    if 'treatment_reference' in fields and not REFERENCE_SKIP.search(text) and (price := PRICE_REQUEST.search(text)):
        put('treatment_price_reference', PRICE_REFERENCE_ID, price[0])
    if source.keys() & {'price_krw_l', 'dose_l_m2'}:
        if 'treatment_price_reference' in source:
            raise ValueError('액상 약품 입력과 구리시 납품 단가 중 이번 비교에 쓸 기준을 알려주세요.')
        fields.pop('treatment_price_reference', None)
    return fields, list(source.values())


def try_respond(previous, text, regions, *, config=None):
    previous = previous or {}
    active = previous.get('route') == KIND and not re.search(r'새\s*질문|처음부터', text)
    matches = list(OPTION.finditer(text))
    named_plan = any(match[1] for match in matches)
    material_question = MATERIAL_TOPIC.search(text)
    reference = REFERENCE_REQUEST.search(text)
    price_request = PRICE_REQUEST.search(text)
    reference_edit = reference or price_request or previous.get('fields', {}).get('treatment_reference') and REFERENCE_SKIP.search(text)
    initial = TREATMENT.search(text) and re.search(r'도로|노면', text) and (len(matches) >= 2 or material_question)
    update = named_plan or TOTAL.search(text) or DURATION.search(text) or DAY_TOKEN.search(text) or SEGMENTS.search(text) or ONLY_OBSERVED.search(text) or ALLOW_ASSUMPTIONS.search(text) or re.search(
        r'약제.{0,12}이틀|(?:km|킬로미터)\s*당\s*(?:살포비|처리비|작업비)|(?:회|살포)\s*당\s*(?:별도\s*)?출동비|PM\s*(?:10|2\.5)\s*(?:기준\s*배출|저감률|감축률)', text, re.I)
    if not (initial or active and (update or material_question or reference_edit or INTERVAL_TOPIC.search(text))):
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
    from .provider import ProviderError
    from .source_selection import select

    try:
        fields, source = _updates(text, retained, matches, reference)
        if region:
            if retained.get('region') and retained['region'] != region:
                named = {item['key'] for item in source}
                for key in ('per_km_krw', 'per_visit_krw', *EFFECT_FIELDS, *MATERIAL_INPUTS, 'distance_includes_material',
                            'treatment_reference', 'treatment_price_reference'):
                    if key not in named:
                        fields.pop(key, None)
                for role in 'AB':
                    if role+'.area_m2_per_visit' not in named:
                        fields.get(role, {}).pop('area_m2_per_visit', None)
            fields.update(region=region, region_name=next(row['name'] for row in regions if row['code'] == region))
        if 'treatment_reference' not in fields:
            fields.pop('treatment_price_reference', None)
        missing = [] if 'total_km' in fields else ['대상 도로 전체 길이(km)']
        missing.extend(role+'안의 회당 거리와 횟수' for role in 'AB' if not {'km', 'visits'} <= fields.get(role, {}).keys())
        if issue:
            return answer(str(issue), pending=True)
        if price_request and 'treatment_reference' not in fields and not REFERENCE_SKIP.search(text):
            return answer('국내 도심 포장도로의 염화칼슘 실증 살포량을 기준으로 구리시 납품 단가를 적용할까요? 적용하려면 “염화칼슘 실증 참고값과 약품비도 공개 단가로”라고 알려주세요.', pending=True)
        material_inputs(fields)
        selected = []
        if config is not None and source:
            selected = select(text, source,
                              '도로 약제 살포의 도로 길이·대안별 거리·횟수·일정·구간 중복과 공통 폭·약품량·단가·비용 범위·배출 입력을 확인하세요. '
                              '같은 대안의 살포일과 구간 중복은 별개입니다. 두 항목을 명시했다면 두 ID를 함께 고르세요. '
                              '염화칼슘 실증 참고값을 사용해 달라는 후보가 있으면 해당 출처 ID 입력도 확인하세요.', config)
        result = build(fields, state['question']) if not missing else None
        if selected:
            values = {row['key']: row['value'] for row in selected}
            state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=values, applied_fields=values,
                proposals=[dict(key=row['key'], value=str(row['value']) if isinstance(row['value'], (dict, list)) else row['value'],
                                quote=row['quote'], status='accepted', reason='원문의 대안과 조건을 확인함') for row in selected])
    except ProviderError as error:
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code, ai_updates={}, applied_fields={})
        return answer('AI가 이번 살포 조건을 모두 확인하지 못했습니다. 기존 조건은 유지했습니다. 바꿀 조건을 다시 보내 주세요.', pending=True)
    except (ValueError, KeyError) as error:
        return answer(str(error) if isinstance(error, ValueError) else '두 안의 회당 거리(km)와 횟수를 확인해 주세요.', pending=True)
    state.update(fields=fields, result=result)
    if missing:
        if fields.get('material_requested'):
            inputs = missing + [LABELS[key] for key in MATERIAL_INPUTS if key not in fields
                                and not (key == 'spray_width_m' and all('area_m2_per_visit' in fields.get(role, {}) for role in 'AB'))]
            return answer(MATERIAL_ORDER+' A·B안을 비교하려면 '+', '.join(inputs)+'을 알려주세요.', pending=True)
        return answer(' · '.join(missing)+'을 알려주세요.', pending=True)
    return answer(result['summary'])
