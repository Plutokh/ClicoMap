"""Calculate the distance-based transport part of a forestry policy comparison."""

from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
import re

from .conversation_state import archive_result
from .extraction_grounding import MONEY_NUM, number_value
from .region_intake import resolve


KIND = 'transport_cost'
DISTANCE = re.compile(r'왕복\s*(?:운반\s*)?거리(?:는|가|를)?\s*([\d,]+(?:\.\d+)?)\s*km(?![A-Za-z])', re.I)
TRIPS = re.compile(r'(?:총\s*|전체\s*|누계\s*)(?:운행\s*|운반\s*)?([\d,]+)\s*회')
RATE = re.compile(rf'(?:차량\s*)?(?:1\s*)?km\s*당\s*(?:운반\s*)?(?:단가\s*[는은]?\s*)?({MONEY_NUM})\s*원', re.I)
YEARS = re.compile(r'(?<![\d.])(\d{1,2})\s*년간')
FORESTRY = re.compile(r'산림|나뭇가지|산림\s*잔재물')
NEEDED = {
    'round_trip_km': '한 번 운행하는 왕복 거리는 몇 km인가요?',
    'trips': '평가 기간 전체의 왕복 운행은 총 몇 회인가요?',
    'rate_krw_km': '운반 계약에서 차량 1km당 적용할 단가는 얼마인가요?',
}


def build(fields, question):
    from .conversation_models import _envelope, _input, _metric

    distance, trips, rate = (fields[key] for key in NEEDED)
    if not 0 < distance <= 100_000 or type(trips) is not int or not 0 <= trips <= 1_000_000 or type(rate) is not int or not 0 <= rate <= 10**9:
        raise ValueError('왕복 거리, 전체 왕복 운행 횟수, km당 단가의 범위를 확인해 주세요.')
    vehicle_km = Decimal(str(distance))*trips
    expense = int((vehicle_km*rate).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    inputs = [_input(label, value, unit, '사용자가 제시한 산정 조건') for label, value, unit in (
        ('회당 왕복거리', distance, 'km/회'), ('기간 내 전체 왕복 운행', trips, '회'), ('운반 계약 단가', rate, '원/km'))]
    scope = []
    if fields.get('region_name'):
        scope.append(fields['region_name'])
    if fields.get('years'):
        scope.append(f"{fields['years']}년")
    if scope:
        inputs.insert(0, _input('대상 지역·기간', ' · '.join(scope), basis='사용자 지정'))
    summary = (f'입력한 왕복거리 {distance:g}km로 총 {trips:,}회 운행하면 운행거리는 {vehicle_km:,g}km입니다. '
               f'km당 {rate:,}원을 적용한 거리비용은 {expense:,}원입니다.')
    return _envelope(KIND, '수거 차량의 거리비용', summary,
                     [_metric('거리 기준 운반비', expense, '원'), _metric('총 운행거리', float(vehicle_km), 'km')], [], inputs,
                     dict(method='총 운행거리 = 회당 왕복거리 × 전체 횟수. 거리비용 = 총 운행거리 × km당 단가를 원 단위로 반올림.',
                          source_snapshot={'sources': []}),
                     ['고정 출동비, 상하차, 외부 처리비와 현장 파쇄비는 각 계약 자료가 있으면 별도로 합산합니다.',
                      '미세먼지 배출은 차량과 파쇄 장비의 활동자료·배출계수를 추가해야 비교할 수 있습니다.'],
                     adapter_request=dict(fields=fields, question=question),
                     tables={'거리 기준 운반비': [dict(왕복거리_km=distance, 왕복횟수=trips, 계약단가_원_km=rate,
                                                  운행거리_km=float(vehicle_km), 운반비_원=expense)]})


def try_respond(previous, text, regions):
    opening = FORESTRY.search(text) and '파쇄' in text and re.search(r'수거|운반', text) and re.search(r'비용|운반비', text)
    active = (previous or {}).get('route') == KIND
    matches = {key: list(pattern.finditer(text)) for key, pattern in
               zip(NEEDED, (DISTANCE, TRIPS, RATE), strict=True)}
    if not opening and not (active and (any(matches.values()) or YEARS.search(text)) and not re.search(r'새\s*질문|처음부터|다른\s*정책', text)):
        return None

    from .conversation import new_state

    saved = deepcopy(previous or new_state())
    archive_result(saved)
    fields = {} if opening else saved['fields']
    region, issue = resolve(text, regions)
    if region:
        fields['region_name'] = next(row['name'] for row in regions if row['code'] == region)
    if duration := YEARS.search(text):
        if fields.get('years') != int(duration[1]) and not matches['trips']:
            fields.pop('trips', None)
        fields['years'] = int(duration[1])
    for key, candidates in matches.items():
        if not candidates:
            continue
        match = candidates[0]
        tail = text[match.end():]
        annual_trips = key == 'trips' and re.search(r'(?:연간|매년|해마다|1년\s*기준)\s*$', text[:match.start()])
        if len(candidates) != 1 or annual_trips or re.match(r'\s*(?:[~∼–-]|(?:가|는)?\s*(?:아니|말고))', tail):
            fields.pop(key, None)
            issue = NEEDED[key]
            continue
        amount = float(match[1].replace(',', '')) if key == 'round_trip_km' else number_value(match[1])
        if key == 'round_trip_km' or amount.is_integer():
            fields[key] = amount if key == 'round_trip_km' else int(amount)
        else:
            fields.pop(key, None)
            issue = NEEDED[key]

    question = text if opening else (saved['question']+'\n'+text)[-4000:]
    state = new_state()
    state.update(route=KIND, fields=fields, question=question, revision=saved['revision']+1,
                 history=saved['history'], messages=[*saved['messages'][-38:], dict(role='user', content=text)])
    prompt = issue or next((prompt for key, prompt in NEEDED.items() if key not in fields), '')
    if not prompt:
        try:
            state['result'] = build(fields, question)
        except (ValueError, ArithmeticError) as error:
            prompt = str(error)
    if prompt:
        state['clarification'] = dict(prompt=prompt, choices=[], reason='거리 기준 운반비에 실제 왕복 횟수와 차량 단가를 적용합니다.')
        scope = ('일괄 수거와 현장 파쇄는 운반비, 현장 파쇄비, 외부 처리비를 각각 비교합니다. ' if opening else '')
        applied = f"왕복 {fields['round_trip_km']:g}km를 반영했습니다. " if 'round_trip_km' in fields else ''
        answer = scope+applied+prompt
    else:
        answer = state['result']['summary']+' 파쇄 자체 비용과 미세먼지 영향에는 장비·계약 자료가 더 필요합니다.'
    state['messages'].append(dict(role='assistant', content=answer))
    return state


def validate_result(result):
    request = result['adapter_request']
    if build(request['fields'], request['question']) != result:
        raise ValueError('왕복 운행 조건과 운반비가 저장된 계산 기록과 일치하지 않습니다.')
    return result
