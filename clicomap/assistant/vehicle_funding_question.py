"""Ground the vehicle and infrastructure costs in the current conversation."""

from copy import deepcopy
import re

from clicomap.planning.vehicle_funding import CHARGER, SPECS, missing
from clicomap.reporting.vehicle_funding import BOUNDARY, EFFECT, KIND, build

from .conversation_state import archive_result, result_revision
from .extraction_grounding import MONEY_NUM, NEG, VALUE_ATTACHMENT as ATTACH, number_value
from .provider import ProviderError
from .region_intake import is_region_reply
from .road_distance_range_question import _place
from .source_selection import select
from .sweeping_service_question import RESET
from .vehicle_policy_intake import scrappage_requested


SCRAP = r'(?:조기\s*폐차|폐차\s*지원)'
ELECTRIC = r'(?:전기\s*(?:화물\s*)?(?:차|트럭)|전기\s*동력\s*화물차)'
TRUCK = r'화물\s*차|트럭'
CHARGING = r'충전\s*(?:기|소|시설|설비|인프라)(?:\s*(?:의|설치))?\s*(?:공사비|공사\s*비용|설치비|설치\s*비용|구축비|비용)'
COUNT = r'(?<![\d,.-])(?P<number>-?(?:\d{1,3}(?:,\d{3})+|\d+))\s*대(?!\s*당)'
PERIOD = r'(?<![\d.-])(?P<number>-?\d{1,2})\s*년\s*(?:간|동안|기준|으로|만)'
UNIT_RATE = r'(?:대당|한\s*대당|1\s*대당)'
SUBSIDY = r'(?:공공\s*)?(?:지원금|보조금|지원\s*단가)'
MONEY = rf'(?P<number>{MONEY_NUM})\s*원'
CITY_SHARE = rf'시비\s*(?:부담액|부담금|분담액){ATTACH}{MONEY}(?!\s*/)'
AMOUNTS = {
    'scrap_rate': rf'(?:{SCRAP}\s*(?:차량\s*)?{UNIT_RATE}\s*{SUBSIDY}|{UNIT_RATE}\s*{SCRAP}\s*{SUBSIDY}){ATTACH}{MONEY}',
    'ev_rate': rf'(?:{ELECTRIC}\s*{UNIT_RATE}\s*{SUBSIDY}|{UNIT_RATE}\s*{ELECTRIC}\s*{SUBSIDY}){ATTACH}{MONEY}',
    'charger_cost': rf'{CHARGING}{ATTACH}(?:총\s*)?{MONEY}(?!\s*/)',
    'charger_city_share': rf'{CHARGING}\s*(?:중|에서)\s*{CITY_SHARE}',
}
SCOPE_PHRASES = {
    'excluded': rf'{CHARGING}{ATTACH}(?:이번\s*)?(?:비교(?:에서|에는)?\s*)?(?:빼|제외)',
    'city': rf'{CHARGING}{ATTACH}(?:전액\s*)?시비(?:에|로)\s*(?:만\s*)?(?:넣|포함|반영|부담|집행|계산)|{CHARGING}{ATTACH}전액\s*시비',
}
BOUND = r'\s*(?:이상|이하|미만|초과|까지|[~∼～]|(?:에서|또는)\s*\d)'
OTHER_FUNDING = r'국비|도비|군비|구비|민간|자부담|분담|시비\s*\d+(?:\.\d+)?\s*%'


def grounded(text, place, quote, pending, fields):
    records = {}

    def put(key, value, evidence, label):
        if key in records and records[key]['value'] != value:
            raise ValueError(f'{label}에 적용할 값을 하나로 알려주세요.')
        records[key] = dict(key=key, value=value, quote=evidence, label=label)

    def numbers(key, pattern, *, bare=None):
        label = SPECS[key][0]
        matches = list(re.finditer(pattern, text))
        if not matches and bare and pending == (key,):
            matches = list(re.finditer(rf'^\s*{bare}\s*(?:입니다|이요|예요|요)?[.!]?$', text))
        for match in matches:
            tail = text[match.end():]
            if re.match(NEG, tail):
                continue
            if key.endswith('_count'):
                prefix = text[max(0, match.start()-26):match.start()]
                if re.search(r'(?:매년|매해|해마다|연간)\s*(?:(?:경유|노후|신형|화물차)\s*)*$', prefix) or re.match(r'\s*씩', tail):
                    raise ValueError(f'{label}를 평가 기간 전체 합계로 알려주세요.')
            if key in ('charger_cost', 'charger_city_share') and re.match(r'\s*(?:씩|당)', tail):
                raise ValueError('충전기 한 대 가격 대신 이번 평가에 적용할 충전기 공사비 합계를 알려주세요.')
            if re.match(BOUND, tail):
                raise ValueError(f'{label}에 적용할 값 하나를 알려주세요.')
            amount = number_value(match['number'])
            if not amount.is_integer():
                raise ValueError(f'{label}은 정수로 알려주세요.')
            put(key, int(amount), match[0], label)

    if place:
        put('place', place, quote, '대상 지역')
    numbers('scrap_count', rf'{SCRAP}(?:\s*대수)?{ATTACH}{COUNT}', bare=COUNT)
    numbers('scrap_count', rf'{COUNT}\s*(?:를|을)?\s*조기\s*폐차')
    numbers('ev_count', rf'{ELECTRIC}(?:\s*지원\s*대수)?{ATTACH}{COUNT}', bare=COUNT)
    numbers('years', PERIOD)
    for key, pattern in AMOUNTS.items():
        numbers(key, pattern, bare=MONEY)
    if pending == ('charger_city_share',) or fields.get('charger_scope') == 'city_share':
        numbers('charger_city_share', rf'^\s*{CITY_SHARE}')

    if 'charger_city_share' in records:
        put('charger_scope', 'city_share', records['charger_city_share']['quote'], CHARGER['city_share'])
    for scope, phrase in SCOPE_PHRASES.items():
        if match := re.search(phrase, text):
            tail = text[match.end():]
            if scope == 'city' and re.match(r'\s*(?:이|가|은|는)?\s*(?:아니|하지\s*마|하지\s*않|지\s*마|지\s*않|으면\s*안)', tail):
                put('charger_scope', 'unresolved', match[0], CHARGER['unresolved'])
            else:
                put('charger_scope', scope, match[0], CHARGER[scope])
    if (other := re.search(rf'{CHARGING}[^.!?;\n]{{0,45}}(?:{OTHER_FUNDING})', text)) and 'charger_city_share' not in records:
        # A stated split prevents a prior full city charge from being reused.
        records.pop('charger_scope', None)
        put('charger_scope', 'unresolved', other[0], CHARGER['unresolved'])
    return list(records.values())


def try_respond(previous, text, regions, *, config=None):
    from .conversation import new_state

    old = previous or {}
    active = old.get('route') == KIND and not re.search(RESET, text)
    opening = bool(re.search(TRUCK, text) and scrappage_requested(text) and re.search(ELECTRIC, text)
                   and re.search(r'비교|대비|대신|두\s*안', text))
    if not (opening or active):
        return None
    if active and re.search(r'다른\s*(?:질문|정책)|보일러\s*(?:지원|교체)|차량\s*운행\s*제한', text):
        return None

    fields = deepcopy(old['fields']) if active else {}
    pending = tuple((old.get('pending_recheck') or {}).get('keys', ())) if active else ()
    place, quote, issue = _place(text, regions)
    region_reply = place and (is_region_reply(text, place['code'], regions) if 'code' in place else
                              re.fullmatch(rf'{re.escape(quote)}\s*(?:입니다|로요)?[.!]?', text))
    if not (opening or region_reply or re.search(r'지역\s*(?:은|을|:)|(?:시|구|군)로\s*(?:봐|바꿔|변경)', text)):
        place, quote, issue = None, None, None

    saved = deepcopy(old or new_state())
    archive_result(saved)
    question = text if not active else (saved['question']+'\n추가 조건: '+text)[-4000:]
    state = new_state()
    state.update(route=KIND, fields=fields, question=question, revision=saved['revision']+1, history=saved['history'],
                 messages=[*saved['messages'][-38:], dict(role='user', content=text)])

    def finish(summary, keys=(), prompt=''):
        if prompt:
            state['clarification'] = dict(prompt=prompt, choices=[], reason=BOUNDARY)
            if keys:
                state['pending_recheck'] = dict(keys=list(keys), prompt=prompt, origin=KIND)
        state['messages'].append(dict(role='assistant', content='\n\n'.join(filter(None, (summary, prompt)))))
        return state

    try:
        candidates = grounded(text, place, quote, pending, fields)
        if not candidates and not (opening or issue):
            effect_request = re.search(r'감축|배출|PM\s*10|NOx|건강|효과', text, re.I)
            if not (effect_request or re.search(CHARGING, text)):
                return None
            if active and old.get('result'):
                state.update(result=old['result'], result_revision=result_revision(old), view_request='대화')
            if effect_request:
                return finish(EFFECT, *missing(fields))
            keys, prompt = missing(fields)
            return finish('확인된 비용 조건을 유지했습니다.', keys,
                          prompt or '바꿀 충전기 공사비의 부담 범위나 일회성 금액을 알려주세요.')
        updates = {row['key']: row['value'] for row in candidates}
        proposed = {**fields, **updates}
        confirmed = select(text, candidates, '화물차의 정책별 전체 대수, 대당 지급액, 충전기 시비, 기간과 지역을 원문에서 확인하세요. '
                           '충전기 비용은 일회성이며 대당 지원금과 구분합니다.', config) if config and candidates else []
        result = build(proposed, question)
    except ProviderError as error:
        if active and old.get('result'):
            state.update(result=old['result'], result_revision=result_revision(old))
        state['extraction'] = dict(message=text, interpreter='llm_rejected', failure_code=error.code, ai_updates={}, applied_fields={})
        return finish('기존에 확인한 조건을 유지했습니다.', pending, 'AI가 이 입력을 확인하지 못했습니다. 바꿀 값과 단위를 다시 보내 주세요.')
    except (ValueError, OverflowError) as error:
        if active and old.get('result'):
            state.update(result=old['result'], result_revision=result_revision(old))
        return finish('', pending, str(error))
    state.update(fields=proposed, result=result if result['metrics'] else None)
    if confirmed:
        state['extraction'] = dict(message=text, interpreter='compatible_llm', ai_updates=updates, applied_fields=updates,
                                   proposals=[{**row, 'status': 'accepted', 'reason': '사용자가 준 조건과 단위를 확인'} for row in confirmed])
    keys, prompt = (('place',), str(issue)) if issue else missing(proposed)
    lines = [result['summary']]
    if scope := updates.get('charger_scope'):
        lines.append(CHARGER[scope]+'.')
    if opening or not prompt:
        lines.append(EFFECT)
    return finish('\n\n'.join(lines), keys, prompt)
