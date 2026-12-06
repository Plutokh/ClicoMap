"""Recognize process-bound dry/wet quantities and operating-day comparisons."""

import re

from clicomap.planning.manure_basis import BASES, MOISTURE

from .extraction_grounding import NEG, NUM, number_value


NH3 = r'NH\s*[3₃]|암모니아'
BASIS = r'습\s*(?:중량|질량)|건조\s*(?:중량|질량)|습중|건중'
EXTENSION = re.compile(r'수분\s*(?:함량|율|기준)|함수율|총\s*고형물|습중량|건조중량|건\s*물량|톤\s*당\s*효과|연간\s*전체\s*효과|'+NH3,re.I)
CAPTURE_BASIS = re.compile(
    rf'(?:처리량|반입량|계근값|반입\s*중량)(?:의\s*기준)?\s*(?:은|는|이|가|:)?\s*(?P<after>{BASIS})|'
    rf'(?P<before>{BASIS})\s*(?:기준\s*)?(?:의\s*)?(?:처리량|반입량|가동일당|하루|계근값)|'
    rf'^(?P<alone>{BASIS})\s*(?:기준)?\s*(?:입니다|이에요|이요|으로|으로요|예요)?[.!]?\s*$'
)
MOIST = re.compile(rf'(수분\s*(?:함량|율)|함수율|총\s*고형물(?:\s*함량)?|건물률)\s*(?:은|는|이|가|을|를|:)?\s*({NUM})\s*(?:%|퍼센트)')
RATE_TOPIC = rf'(?:{NH3})\s*(?P<kind>배출|저감|감축)\s*(?:계수|원단위)\s*(?:는|은|이|가|:)?\s*'
TONNES = r'톤|t(?![A-Za-z])'
RATE = re.compile(
    RATE_TOPIC+rf'(?P<value>{NUM})\s*(?P<unit>kg|g)\s*(?:(?:{NH3})\s*)?/\s*(?P<basis>{BASIS}|습|건조)\s*(?:기준\s*)?(?:{TONNES})',
    re.I)
RATE_PREFIX_BASIS = re.compile(
    RATE_TOPIC+rf'(?P<basis>{BASIS}|습|건조)\s*(?:기준\s*)?(?:{TONNES})\s*당\s*(?P<value>{NUM})\s*(?P<unit>kg|g)(?![A-Za-z])',
    re.I)
DAY_COMPARISON = re.compile(
    rf'(?P<base>(?:기존|기준|현재)(?:은|는)?\s*(?:연간|연)\s*(?:실제\s*가동일(?:수)?\s*(?:은|는|:)?\s*)?(?P<x>{NUM})\s*일)'
    rf'\s*(?:에서|,|→|→\s*|이고)?\s*(?P<alt>(?:대안|변경\s*후|이후|추가\s*후)(?:은|는)?\s*(?:연간|연)\s*(?:실제\s*가동일(?:수)?\s*(?:은|는|:)?\s*)?(?P<y>{NUM})\s*일)'
    rf'|(?P<from>(?:연간|연)\s*(?:실제\s*가동일(?:수)?\s*(?:은|는|:)?\s*)?(?P<start>{NUM})\s*일)\s*(?:에서|→)\s*'
    rf'(?P<to>(?:연간|연)?\s*(?P<end>{NUM})\s*일)(?:로|으로)?(?=[^.!?]*(?:비교|비례|암모니아|NH\s*[3₃]|늘어|줄어|가동))',
    re.I)
AFTER_DAYS = re.compile(
    rf'(?:대안|변경\s*후|추가\s*후|주말\s*(?:가동|운영)을?\s*추가(?:해서?|한\s*뒤))(?:은|는)?\s*'
    rf'(?:(?:가축\s*)?분뇨(?:를|을)\s*)?(?:연간|연)\s*'
    rf'(?:실제\s*가동일(?:수)?\s*(?:은|는|:)?\s*)?({NUM})\s*일',re.I)
OBSERVED_ONLY = re.compile(r'실측(?:\s*자료|값)?(?:으?로)?\s*만')
PROFILE_REQUEST = re.compile(r'(?:돼지|돈사|돈분뇨)\s*슬러리|돈슬러리')
PROFILE_APPLY = re.compile(r'(?P<profile>'+ '|'.join(MOISTURE)+r')\s*(?:돼지\s*|돈사\s*)?슬러리[^.!?\n]{0,24}'
                           r'(?:공개|연구)\s*(?:수분\s*)?(?:참고값|참고치)[^.!?\n]{0,12}(?:적용|사용|써|계산)')
PROFILE_SKIP = re.compile(r'소\s*분뇨|우분|계분|닭\s*분뇨|고액\s*분리\s*후|소화액|음식물\s*(?:혼합|혼입)')
BOUNDED = re.compile(r'\s*(?:이상|이하|초과|미만|[~∼~–-]\s*\d|에서\s*\d|부터\s*\d)')
CHOICES = {name:f'{name} 슬러리의 국립축산과학원 공개 수분 참고값 적용' for name in MOISTURE}
LABELS = {'mass_basis':'처리량의 원래 질량 기준','moisture_pct':'습중량 기준 수분함량 환산값',
          'moisture_input':'수분 또는 총고형물 입력 원문 기준',
          'moisture_profile':'국립축산과학원 자료의 돼지 슬러리 유형',
          'nh3_factor':'NH₃ 계수의 단위·질량 기준','alternative_days':'대안의 연간 실제 가동일',
          'observed_only':'실측만 사용','annual_operating_days':'기준의 연간 실제 가동일'}


def _basis(value):
    return 'wet' if value.startswith('습') else 'dry'


def _days(value):
    number = number_value(value)
    if not number.is_integer() or not 0<=number<=366:
        raise ValueError('기준·대안 연간 실제 가동일을 0~366일의 정수로 알려주세요.')
    return int(number)


def candidates(text):
    """Return verified candidate inputs and spans already consumed as day roles."""
    items, spans = {}, []

    def put(key,value,match):
        if key in items and items[key]['value']!=value:
            raise ValueError(LABELS[key]+'에 여러 값이 있습니다. 적용값을 하나로 알려주세요.')
        items[key] = dict(key=key,label=LABELS[key],value=value,quote=match[0])

    for match in CAPTURE_BASIS.finditer(text):
        if not re.match(NEG,text[match.end():]):
            put('mass_basis',_basis(match['after'] or match['before'] or match['alone']),match)
    for match in MOIST.finditer(text):
        rest = text[match.end():]
        if re.match(NEG,rest):
            continue
        if BOUNDED.match(rest):
            raise ValueError('수분함량 또는 총고형물의 적용값을 백분율 하나로 알려주세요.')
        amount = number_value(match[2])
        from_solids = bool(re.match(r'총|건물',match[1]))
        if not 0<=amount<=100:
            raise ValueError('수분함량 또는 총고형물은 습중량 기준 0~100%입니다.')
        put('moisture_input','solids' if from_solids else 'moisture',match)
        put('moisture_pct',round(100-amount,10) if from_solids else amount,match)
    for regex in (RATE,RATE_PREFIX_BASIS):
        for match in regex.finditer(text):
            rest = text[match.end():]
            if re.match(NEG,rest):
                continue
            if BOUNDED.match(rest):
                raise ValueError('NH₃ 계수는 분모가 표시된 수치 하나를 입력해 주세요.')
            magnitude = number_value(match['value'])/(1000 if match['unit'].lower()=='g' else 1)
            put('nh3_factor',dict(kg_per_tonne=magnitude,basis=_basis(match['basis']),
                                 kind='emission' if match['kind']=='배출' else 'reduction'),match)
    for match in DAY_COMPARISON.finditer(text):
        put('annual_operating_days',_days(match['x'] or match['start']),match)
        put('alternative_days',_days(match['y'] or match['end']),match)
        spans.append(match.span())
    for match in AFTER_DAYS.finditer(text):
        if not any(a<=match.start() and match.end()<=b for a,b in spans):
            put('alternative_days',_days(match[1]),match)
            spans.append(match.span())
    for match in PROFILE_APPLY.finditer(text):
        if not re.match(NEG,text[match.end():]):
            put('moisture_profile',match['profile'],match)
    if observed := OBSERVED_ONLY.search(text):
        put('observed_only',True,observed)
    return items, spans
