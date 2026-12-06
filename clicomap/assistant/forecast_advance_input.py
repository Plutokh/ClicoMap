"""Ground advance contract terms in an existing archived action comparison."""
import re

from clicomap.planning.forecast_advance_commitment import Terms, normalize_notices
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting import forecast_advance_commitment as reporting

from . import forecast_advance_notice_input as notice_input, forecast_advance_payout_input as payout_input
from . import forecast_notice_budget_edge_input as edge_input
from . import forecast_notice_search_input as notice_search_input
from . import forecast_advance_refund_input as refund_input, forecast_advance_revision_input as revision_input
from .extraction_grounding import MONEY_NUM
from .forecast_replay_actions import ACTION_PATTERN, read_cost
from .forecast_vote_budget_question import requested as requested_budget


OPEN = '사전 확정·환급 비교'
RECHECK = '시행일에 전날 관측 예보로 재확인'
KEEP = '확정 후 예보를 다시 확인하지 않음'
MINIMUM = '사전 확정 최소 예산'
SUMMARY = '사전 확정 결과'
MODEL_COMPARISON = '예보별 결과 비교'
PAUSE_COMPARISON = '중단 전후 비교'
PAUSE_MODELS = '중단 전후 예보 비교'
CLEAR_CHANGES = '날짜별 변경 취소'
PAYMENT_NOTE = ('확정일에는 예약금을 차감하고 시행일에는 남은 비용을 지급합니다. '
                '재확인이나 잔액 부족으로 취소하면 입금일에 환급액을 다시 쓸 수 있습니다. 기본 입금일은 취소 당일입니다.')
_LEADS = {'시행일': 0, '전날': 1, '전일': 1, '하루전': 1, '이틀전': 2, '사흘전': 3, '나흘전': 4}
_AMOUNT = rf'{MONEY_NUM}\s*원'
_BEFORE = r'전날|전일|(?:하루|이틀|사흘|나흘|[0-9]{1,3}\s*일)\s*전'
_LEAD = rf'시행일|{_BEFORE}'
_COST_CREDIT = re.compile(r'\s*(?:이고|이며|은|는|이|가)?\s*(?:하루\s*)?(?:시행|집행|운영)\s*비(?:용)?에\s*'
                          r'포함(?:됩니다|돼요|돼|되게\s*해\s*줘|해\s*줘|되고)\s*[.?!。！？]?$')
_NEGATED_TERM = (r'\s*(?:(?:는|도|를)\s*)?(?:하지\s*않|허용되지\s*않|'
                 r'안\s*(?:해|돼|되|됩|됨|하|합|함)|못\s*(?:해|하|합|함)|할\s*수\s*없|불가|금지|없이)')
_BOOKING_TIME = re.compile(rf'(?P<lead>{_BEFORE})\s*(?:에|까지)?\s*예약(?!금|\s*취소|{_NEGATED_TERM})')
_CANCEL_TIME = re.compile(rf'(?P<lead>{_BEFORE})\s*(?:에|까지만|까지)?\s*취소(?!\s*(?:금액|수수료|환급)|{_NEGATED_TERM})')
_CANCEL_EDIT = re.compile(rf'(?:그럼\s*|그러면\s*)?취소(?:는|를|일은|일을)?\s*(?P<lead>{_BEFORE})'
                          r'(?:까지만|까지|에|로)?\s*(?:가능(?:해요|합니다|하게)?|할\s*수\s*있(?:어요|습니다)|'
                          r'바꿔\s*줘(?:요)?)?\s*[.?!。！？]?$')
_FIELDS = re.compile(
    rf'(?:(?P<lead>{_LEAD})(?:에)?\s*(?:확정|예약(?!금))|'
    rf'예약금(?:은|을|으로)?\s*(?P<hold>{_AMOUNT})|'
    rf'(?:취소\s*(?:시|때|하면)\s*)?(?:환급액(?:은|을|으로)?\s*(?P<refund>{_AMOUNT})|'
    rf'(?P<paid>{_AMOUNT})(?:을|를)?\s*환급|(?P<full>전액\s*환급)|(?P<none>환급\s*없음)))'
)
_ACTION_PREFIX = re.compile(r'^(?:사전\s*확정(?:\s*조건)?\s*[:：]\s*)?')
_FORECAST_EVIDENCE = re.compile(r'(?:(?:지금\s*)?비교에\s*쓴\s*|같은\s*조건의\s*)?'
                                r'예보(?:의|별)?\s*(?:성능|정확도)\s*(?:근거(?:\s*보기)?|도?\s*비교해\s*줘(?:요)?)[.!?]?$')
_ENDING = re.compile(r'(?:(?:하고|그리고|으로|로|씩)\s*)?(?:비교해\s*줘(?:요)?|검토해\s*줘(?:요)?|'
                     r'(?:낮춰|올려|바꿔|변경해)\s*줘(?:요)?|비교)?[.?!。！？]?')
_KEYS = ('lead_days', 'hold_krw', 'refund_krw')
_RECHECK_REPLY = re.compile(r'시행일(?:에)?\s*전날\s*관측(?:\s*예보)?(?:로)?\s*재확인'
                            r'(?:하고\s*(?:경보\s*)?기준\s*미달(?:이면|\s*시)\s*취소)?')
_KEEP_REPLY = re.compile(r'(?:확정\s*후\s*)?예보(?:를)?\s*(?:다시\s*)?확인하지\s*않(?:음|아도\s*돼|을게요)')
_MODEL_VIEW = re.compile(
    r'(?:(?:그럼|그러면)\s+)?(?:(?:같은|변경한|바꾼)\s*(?:지급\s*일정|예산|조건)(?:에서|으로|로)\s*)?'
    r'(?:예보|모델)\s*별(?:로)?\s*(?:(?:결과|대응일과\s*(?:비용|집행액))(?:를|을)?\s*)?'
    r'비교(?:해\s*줘(?:요)?|해\s*볼까(?:요)?)?[.?!。！？]?'
)
_PAUSE_VIEW = re.compile(r'(?:운영\s*)?중단\s*전후(?:를|의)?\s*(?:(?P<models>예보\s*별(?:로)?|예보)\s*)?'
                         r'(?:비교(?:해\s*줘(?:요)?)?|차이(?:를)?\s*(?:보여\s*줘(?:요)?|알려\s*줘(?:요)?))[.?!]?$')


def _lead_days(text):
    value = re.sub(r'\s+', '', text)
    return _LEADS[value] if value in _LEADS else int(value[:-2])


def _cash(text):
    amount, issue = read_cost('금액 ' + text, '금액')
    return amount if issue is None else None


def _fields(text):
    fields = []
    remaining = text.strip(' \t,，')
    while match := _FIELDS.match(remaining):
        if match['lead']:
            fields.append(('lead_days', _lead_days(match['lead'])))
        elif match['hold']:
            fields.append(('hold_krw', _cash(match['hold'])))
        else:
            amount = match['refund'] or match['paid']
            fields.append(('refund_krw', 'full' if match['full'] else 0 if match['none'] else _cash(amount)))
        remaining = remaining[match.end():].strip(' \t,，')
    if fields and (_ENDING.fullmatch(remaining) or fields[-1][0] == 'hold_krw' and _COST_CREDIT.fullmatch(remaining)):
        return fields
    return None


def _actor(text):
    value = _ACTION_PREFIX.sub('', text)
    match = ACTION_PATTERN.match(value)
    if match is None:
        return None, None
    return match.lastgroup, re.sub(r'^\s*(?:은|는|에는)?\s*', '', value[match.end():])


def _grounded(fields, *, keep_unresolved=False):
    by_key = {}
    for key, value in fields:
        by_key.setdefault(key, set()).add(value)
    return {key: next(iter(values)) if len(values) == 1 else None for key, values in by_key.items()
            if keep_unresolved or len(values) == 1 and None not in values}


def _terms(text):
    action, tail = _actor(text)
    if action is None or not re.search(r'확정|예약|환급', tail):
        return None
    fields = _fields(tail)
    return {action: _grounded(fields, keep_unresolved=True)} if fields else {}


def _recheck(text):
    clean = text.rstrip('.!?。！？')
    if clean == RECHECK or _RECHECK_REPLY.fullmatch(clean):
        return True
    if clean == KEEP or _KEEP_REPLY.fullmatch(clean):
        return False
    return None


def _ambiguous_field(text):
    if text.startswith('예약금'):
        return 'hold_krw'
    if '환급' in text and re.match(r'취소|환급|전액', text):
        return 'refund_krw'
    return None


def _revision_fields(fields):
    if not fields:
        return None
    values = _grounded(fields, keep_unresolved=True)
    if 'lead_days' in values or None in values.values():
        return None
    return values


def _store_change(existing, new, *, strict=False):
    identity = new['action'], new['effective']
    for index, row in enumerate(existing):
        if (row['action'], row['effective']) != identity:
            continue
        if strict and any(key in row and row[key] != value for key, value in new.items()):
            return existing, '같은 조치의 같은 변경일에 조건이 여러 가지입니다. 날짜·기준·금액을 한 번에 알려주세요.'
        return [*existing[:index], {**row, **new}, *existing[index+1:]], None
    return [*existing, new], None


def _dated_change(text):
    header = revision_input.header(text)
    if header is None:
        return None
    row, tail = header
    if 'effective' not in row:
        return None, '실제 달력에 있는 변경일을 알려주세요.'
    values = _revision_fields(_fields(tail))
    if values is None:
        return None, '날짜별 변경의 예약금이나 환급액을 하나씩 알려주세요. 확정까지 걸리는 일수는 기존 조건을 사용합니다.'
    return {**row, **values}, None


def _booking_timing(text):
    """Keep a service-relative cancellation deadline separate from refund and forecast timing."""
    bookings = list(_BOOKING_TIME.finditer(text))
    cancellations = list(_CANCEL_TIME.finditer(text))
    if len(bookings) != 1 or len(cancellations) != 1 or cancellations[0].start() <= bookings[0].end():
        return None
    booking, cancellation = bookings[0], cancellations[0]
    return [('lead_days', _lead_days(booking['lead'])),
            ('cancel_before_service_days', _lead_days(cancellation['lead']))]


def booking_sources(text, scope, previous):
    """Prepare literal candidates only for the booking fields updated in this turn."""
    draft = scope.get('unassigned_booking', {})
    saved = previous.get('unassigned_booking', {})
    rows = []
    previous_terms = previous.get('terms', {})
    if _booking_timing(text):
        for pattern, key, label in (
            (_BOOKING_TIME, 'lead_days', '시행일 기준 예약 시점'),
            (_CANCEL_TIME, 'cancel_before_service_days', '시행일 기준 취소 가능 시점'),
        ):
            match = pattern.search(text)
            value = _lead_days(match['lead'])
            scoped_lead = key == 'lead_days' and any(val.get(key) == value and previous_terms.get(action, {}).get(key) != value
                                                     for action, val in scope['terms'].items())
            if scoped_lead or draft.get(key, scope.get(key)) == value and saved.get(key, previous.get(key)) != value:
                rows.append(dict(key=key, label=label, quote=match[0], value=value))
    elif match := _CANCEL_EDIT.fullmatch(text):
        key = 'cancel_before_service_days'
        value = _lead_days(match['lead'])
        if draft.get(key, scope.get(key)) == value and saved.get(key, previous.get(key)) != value:
            rows.append(dict(key=key, label='시행일 기준 취소 가능 시점', quote=match[0], value=value))
    if ending := _COST_CREDIT.search(text):
        matches = [match for match in _FIELDS.finditer(text) if match['hold'] and match.end() == ending.start()]
        if len(matches) == 1 and (value := _cash(matches[0]['hold'])) is not None:
            terms = scope['terms']
            changed = [key for key, term in terms.items() if term.get('hold_krw') == value and
                       previous_terms.get(key, {}).get('hold_krw') != value]
            if (draft.get('hold_krw') == value and saved.get('hold_krw') != value) or len(changed) == 1:
                quote = text[matches[0].start():ending.end()]
                rows.append(dict(key='hold_krw', label='시행 비용에 포함된 예약금 (원)', quote=quote, value=value))
    return rows


def assign_booking(scope, action):
    booking = scope.get('unassigned_booking')
    if not booking:
        return scope
    order = {key: value for key, value in booking.items() if key in _KEYS}
    updated = _update_terms(scope, {action: order})
    updated.pop('unassigned_booking', None)
    if 'cancel_before_service_days' in booking:
        updated['cancel_before_service_days'] = booking['cancel_before_service_days']
        updated.pop('recheck', None)
    return updated


def booking_prompt(scope, actions):
    if booking := scope.get('unassigned_booking'):
        terms = []
        if 'lead_days' in booking:
            terms.append(f"시행 {booking['lead_days']}일 전 예약")
        if 'cancel_before_service_days' in booking:
            terms.append(f"시행 {booking['cancel_before_service_days']}일 전 취소 가능")
        if 'hold_krw' in booking:
            terms.append(f"예약금 {booking['hold_krw']:,}원")
        names = tuple(RESPONSE_ACTIONS[action] for action in (actions or RESPONSE_ACTIONS))
        return '확인한 예약 조건은 ' + ' · '.join(terms) + '입니다. 어느 조치에 적용할까요?', names
    deadline = scope.get('cancel_before_service_days')
    if deadline is not None and 'recheck' not in scope:
        return (f"시행 {deadline}일 전 취소 조건을 기록했습니다. 현재 비교에서는 시행일에 전날 관측 예보를 다시 확인해 취소하거나, "
                "확정 후 재확인 없이 진행할 수 있습니다. 어느 조건으로 계산할까요?", (RECHECK, KEEP))
    return None, ()


def split_opening(text, segments):
    """Extract anchored contract fragments before they reach the ordinary budget parser."""
    terms, remainder, check = {}, [], set()
    active = None
    active_revision = None
    changes = []
    change_issue = None
    refund_delays = {}
    refund_delay_issue = None
    notices = []
    notice_models = False
    requested_finance = False
    unassigned_booking = []
    cancellation_deadlines = []
    for raw, masked, separator in segments:
        clause = masked.strip()
        action, tail = _actor(clause)
        if clause.rstrip('.!?。！？') == OPEN:
            requested_finance = True
        elif (notice := notice_input.requested(clause)) and notice[0]:
            notices.extend(notice_input.queries(notice[0]))
            requested_finance = True
            active = active_revision = None
        elif notices and notice_input.compares_models(clause):
            notice_models = True
            active = active_revision = None
        elif dated := _dated_change(clause):
            active_revision, issue = dated
            active = None
            requested_finance = True
            if issue:
                change_issue = issue
            else:
                changes, conflict = _store_change(changes, active_revision, strict=True)
                change_issue = conflict or change_issue
        elif timing := refund_input.requested(clause):
            delays, issue = timing
            active = active_revision = None
            requested_finance = True
            if issue:
                refund_delay_issue = issue
            else:
                if any(key in refund_delays and refund_delays[key] != days for key, days in delays.items()):
                    refund_delay_issue = '같은 조치에 환급 입금일이 여러 가지입니다. 취소 후 며칠에 들어오는지 하나만 알려주세요.'
                refund_delays.update(delays)
        elif active_revision and (fields := _fields(clause)):
            values = _revision_fields(fields)
            if values:
                changes, conflict = _store_change(changes, {**active_revision, **values}, strict=True)
                change_issue = conflict or change_issue
            else:
                change_issue = '날짜별로 바꿀 예약금이나 환급액을 하나씩 알려주세요.'
        elif active_revision and _ambiguous_field(clause):
            change_issue = '날짜별로 바꿀 예약금이나 환급액을 하나씩 알려주세요.'
        elif (option := _recheck(clause)) is not None:
            check.add(option)
        elif booking := _booking_timing(clause):
            if action is None:
                unassigned_booking.extend(booking)
                remainder.append(raw + separator)
            else:
                terms.setdefault(action, []).extend((key, value) for key, value in booking if key in _KEYS)
                cancellation_deadlines.extend(value for key, value in booking if key == 'cancel_before_service_days')
                active = action
                remainder.append(RESPONSE_ACTIONS[action] + (separator or ' '))
            requested_finance = True
        elif action is not None and (fields := _fields(tail)):
            active = action
            terms.setdefault(active, []).extend(fields)
            requested_finance |= any(key != 'lead_days' for key, _ in fields)
        elif active is not None and (fields := _fields(clause)):
            terms[active].extend(fields)
            requested_finance |= any(key != 'lead_days' for key, _ in fields)
        elif active is not None and (key := _ambiguous_field(clause)):
            terms[active].append((key, None))
            requested_finance = True
        elif unassigned_booking and (fields := _fields(clause)):
            unassigned_booking.extend(fields)
        else:
            remainder.append(raw + separator)
            active = None
            active_revision = None
        if re.search(r'[;；\r\n]', separator) or re.search(r'[.?!。！？]\s*$', clause):
            active = None
            active_revision = None
    if not requested_finance:
        return None, text
    result = dict(terms={key: _grounded(value) for key, value in terms.items()}, budget={})
    if unassigned_booking:
        if booking := _grounded(unassigned_booking):
            result['unassigned_booking'] = booking
    if len(set(cancellation_deadlines)) == 1:
        result['cancel_before_service_days'] = cancellation_deadlines[0]
    elif cancellation_deadlines:
        result['cancel_timing_issue'] = '조치마다 앞당긴 취소일이 다릅니다. 시행일에 재확인하거나 확정 후 재확인하지 않는 비교 조건을 선택해 주세요.'
    if changes:
        result['changes'] = changes
    if change_issue:
        result['change_issue'] = change_issue
    if refund_delays:
        result['refund_delays'] = refund_delays
    if refund_delay_issue:
        result['refund_delay_issue'] = refund_delay_issue
    if notices:
        result.update(notice_query=notice_input.unique(notices), notice_models=notice_models)
    if len(check) == 1 and not cancellation_deadlines:
        result['recheck'] = next(iter(check))
    return result, ''.join(remainder).strip(' ,，;；\r\n')


def _terms_status(scope, keys, costs=None):
    for key in keys:
        values = scope['terms'].get(key, {})
        for field in _KEYS:
            if field not in values:
                return key, field
        lead, hold, refund = (values[field] for field in _KEYS)
        if lead not in (0, 1, 2):
            return key, 'lead_days'
        if lead == 0 and hold or costs and hold > costs[key]:
            return key, 'hold_krw'
        if refund != 'full' and refund > hold:
            return key, 'refund_krw'
    return None


def prompt_terms(scope, keys, costs=None):
    if scope.get('refund_delay_issue'):
        return scope['refund_delay_issue'], (), None
    if scope.get('change_issue'):
        return scope['change_issue'], (), None
    if scope.get('cancel_timing_issue'):
        return scope['cancel_timing_issue'], (RECHECK, KEEP), None
    if scope.get('unassigned_booking') or 'cancel_before_service_days' in scope:
        prompt, options = booking_prompt(scope, keys)
        if prompt:
            return prompt, options, None
    pending = _terms_status(scope, keys, costs)
    if pending:
        action, field = pending
        name = RESPONSE_ACTIONS[action]
        labels = {
            'lead_days': f'{name}의 확정일을 알려주세요. 시행일, 전날, 이틀 전 중 하나를 선택할 수 있습니다.',
            'hold_krw': f'{name}의 예약금은 얼마인가요? 하루 비용 이내의 원 단위 금액을 알려주세요.',
            'refund_krw': f'{name} 취소 시 얼마가 돌아오나요? 금액, 전액 환급, 환급 없음 중 하나로 알려주세요.',
        }
        if not scope['terms'].get(action):
            return (f'{name}의 확정일, 예약금, 환급액을 알려주세요. '
                    f'“{name} 전날 확정, 예약금 0원, 환급 없음”처럼 적을 수 있습니다.'), (), pending
        return labels[field], (), pending
    if 'recheck' not in scope:
        return ('시행일에 전날 관측으로 다시 예보를 확인하고, 기준에 못 미치면 조치를 취소할까요? '
                + PAYMENT_NOTE), (RECHECK, KEEP), None
    text, choices = revision_input.basis_prompt(scope)
    return text, choices, None


def _reply(text, field):
    value = text.strip().rstrip('.!?。！？')
    if field == 'lead_days':
        match = re.fullmatch(rf'({_LEAD})(?:에|으로|로|요)?', value)
        return _lead_days(match[1]) if match else None
    if field == 'refund_krw':
        if re.fullmatch(r'전액(?:\s*환급)?', value):
            return 'full'
        if re.fullmatch(r'환급\s*없음', value):
            return 0
    if field == 'hold_krw' and (amount := _grounded(_fields(value) or []).get(field)) is not None:
        return amount
    match = re.fullmatch(rf'({_AMOUNT})(?:\s*(?:환급|예약금|이요))?', value)
    return _cash(match[1]) if match else None


def _update_terms(previous, updates):
    updated = {**previous['terms']}
    for action, fields in updates.items():
        merged = {**updated.get(action, {}), **fields}
        updated[action] = {key: value for key, value in merged.items() if value is not None}
    return {**previous, 'terms': updated, 'focus_date': None, 'issue': None, 'pending': None}


def requested(text, scope):
    previous = scope.get('advance')
    if text == OPEN:
        if previous is not None:
            return {**previous, 'notice_query': None, 'notice_search_query': None, 'focus_date': None, 'issue': None}
        prior = scope.get('budget', {})
        return dict(terms={}, budget=prior if prior.get('mode') == 'fixed' else {})
    if previous is None:
        return None
    if match := _CANCEL_EDIT.fullmatch(text):
        value = _lead_days(match['lead'])
        if booking := previous.get('unassigned_booking'):
            return {**previous, 'unassigned_booking': {**booking, 'cancel_before_service_days': value},
                    'issue': None}
        return {**{key: val for key, val in previous.items() if key != 'recheck'},
                'cancel_before_service_days': value, 'cancel_timing_issue': None, 'focus_date': None, 'issue': None}
    if previous.get('unassigned_booking') and (fields := _fields(text)):
        values = _grounded(fields)
        if values:
            return {**previous, 'unassigned_booking': {**previous['unassigned_booking'], **values}, 'issue': None}
    if previous.get('notice_search_query') and previous.get('notice_budget') is not None:
        if text == edge_input.BACK:
            return {**previous, 'notice_budget_edge': None, 'notice_forecast_evidence': False, 'issue': None}
        if _FORECAST_EVIDENCE.fullmatch(text):
            return {**previous, 'notice_budget_edge': None, 'notice_forecast_evidence': True,
                    'notice_search_diagnosis': False, 'focus_date': None, 'issue': None}
        if edge := edge_input.requested(text):
            return {**previous, 'notice_budget_edge': edge, 'notice_forecast_evidence': False,
                    'notice_search_diagnosis': False, 'focus_date': None, 'issue': None}
    if previous.get('notice_budget_edge') is not None or previous.get('notice_forecast_evidence'):
        previous = {**previous, 'notice_budget_edge': None, 'notice_forecast_evidence': False}
    if previous.get('notice_search_query'):
        if text == notice_search_input.BUDGET_BACK:
            return {**previous, 'notice_budget': None, 'notice_search_diagnosis': False, 'focus_date': None, 'issue': None}
        followup = previous.get('notice_budget') is not None or previous.get('issue') == notice_search_input.BUDGET_GUIDE
        if probe := notice_search_input.budget_probe(text, followup=followup):
            ceiling, issue = probe
            return {**previous, 'notice_budget': ceiling, 'notice_search_diagnosis': False, 'focus_date': None, 'issue': issue}
    if previous.get('notice_search_query') and notice_search_input.asks_diagnosis(text):
        models = bool(previous.get('notice_search_models') or re.search(r'예보|모델|공통', text))
        return {**previous, 'notice_search_models': models, 'notice_search_diagnosis': True, 'notice_budget': None,
                'focus_date': None, 'issue': None}
    models = notice_search_input.compares_models(text)
    if models or text == notice_search_input.BASELINE:
        issue = None if previous.get('notice_search_query') else notice_search_input.GUIDE
        return {**previous, 'notice_search_models': models, 'notice_search_diagnosis': False, 'focus_date': None, 'issue': issue}
    if candidate := notice_search_input.requested(text, previous.get('notice_search_query')):
        query, issue = candidate
        if not previous.get('notice_query'):
            issue = '먼저 각 조치의 중단 기간과 기준 공지일을 알려주세요. 그 일정에서 바꿀 공지일 후보를 비교할 수 있습니다.'
        keep_models = bool(previous.get('notice_search_query') and previous.get('notice_search_models'))
        return {**previous, 'notice_search_query': query or previous.get('notice_search_query'),
                'notice_search_models': keep_models, 'notice_search_diagnosis': False, 'notice_budget': None, 'notice_models': False,
                'pause_view': None, 'model_review': False, 'focus_date': None, 'issue': issue}
    if previous.get('notice_query'):
        if text == notice_input.SUMMARY:
            return {**previous, 'notice_models': False, 'notice_search_query': None, 'focus_date': None, 'issue': None}
        if notice_input.compares_models(text) or _MODEL_VIEW.fullmatch(text):
            return {**previous, 'notice_models': True, 'notice_search_query': None, 'focus_date': None, 'issue': None}
    if notice := notice_input.requested(text, previous.get('notice_query')):
        query, issue = notice
        keep_model_view = bool(previous.get('notice_query') and previous.get('notice_models'))
        return {**previous, 'notice_query': query or previous.get('notice_query'), 'notice_models': keep_model_view,
                'pause_view': None, 'model_review': False, 'notice_search_query': None,
                'focus_date': None, 'issue': issue}
    if pause := _PAUSE_VIEW.fullmatch(text):
        return {**previous, 'pause_view': 'models' if pause['models'] else 'summary', 'model_review': False,
                'notice_query': None, 'notice_search_query': None, 'focus_date': None, 'issue': None}
    if _MODEL_VIEW.fullmatch(text):
        return {**previous, 'model_review': True, 'pause_view': None, 'notice_query': None, 'notice_search_query': None,
                'focus_date': None, 'issue': None}
    if text == payout_input.CLEAR:
        return {**previous, 'payout_query': None, 'focus_date': None, 'issue': None}
    if payout := payout_input.requested(text):
        queries, issue = payout
        return {**previous, 'payout_query': queries or previous.get('payout_query'), 'focus_date': None, 'issue': issue}
    if queries := previous.get('payout_query'):
        if selected := payout_input.select(text, [queries] if isinstance(queries, dict) else queries):
            return {**previous, 'payout_query': selected, 'focus_date': None, 'issue': None}
    if text == CLEAR_CHANGES:
        return {**previous, 'changes': [], 'change_issue': None, 'focus_date': None, 'issue': None}
    if dated := _dated_change(text):
        item, error = dated
        changes = previous.get('changes', [])
        if item is not None:
            changes, error = _store_change(changes, item)
        return {**previous, 'changes': changes, 'change_issue': error, 'focus_date': None, 'issue': None}
    if timing := refund_input.requested(text):
        delays, issue = timing
        saved = previous.get('refund_delays', {})
        if delays:
            saved = delays if 'all' in delays else {**saved, **delays}
        return {**previous, 'refund_delays': saved, 'refund_delay_issue': issue, 'focus_date': None, 'issue': None}
    if text in revision_input.BASIS_OPTIONS:
        changes = [dict(row) for row in previous.get('changes', ())]
        pending = next((row for row in changes if 'basis' not in row), None)
        if pending is not None:
            pending['basis'] = revision_input.BASIS_OPTIONS[text]
            return {**previous, 'changes': changes, 'focus_date': None, 'issue': None}
    if (recheck := _recheck(text)) is not None:
        return {**previous, 'recheck': recheck, 'cancel_timing_issue': None, 'focus_date': None, 'issue': None}
    if text == MINIMUM:
        return {**previous, 'budget': {**previous.get('budget', {}), 'mode': 'minimum'}, 'focus_date': None, 'issue': None}
    if text == SUMMARY:
        return {**previous, 'model_review': False, 'pause_view': None, 'notice_query': None, 'notice_search_query': None,
                'focus_date': None, 'issue': None}
    if terms := _terms(text):
        return _update_terms(previous, terms)
    if terms == {}:
        return {**previous, 'issue': '조치 이름과 확정일, 예약금, 취소 환급액을 함께 알려주세요. '
                 '예를 들어 “차량 운행제한 이틀 전 확정, 예약금 1천만원, 취소 시 500만원 환급”처럼 적을 수 있습니다.'}
    pending = previous.get('pending') or _terms_status(previous, scope.get('action_clocks', {}))
    if pending:
        action, field = pending
        if (value := _reply(text, field)) is not None:
            return _update_terms(previous, {action: {field: value}})
    if budget := requested_budget(text, previous.get('budget') or None):
        if not budget.get('trace') and budget.get('amount', {}).get('reference') != 'agreement_minimum':
            return {**previous, 'budget': budget, 'notice_budget': None, 'focus_date': None, 'issue': None}
    return None


def resolve(doc, base, scope, checked_amount):
    if scope.get('issue'):
        return 'prompt', scope['issue'], ()
    keys = base['actions']
    costs = {action['action']: action['daily_cost_krw'] for action in base['budget_request']['actions']}
    refund_delays = scope.get('refund_delays', {})
    moves = ()
    if queries := scope.get('payout_query'):
        moves, issue = payout_input.resolve([queries] if isinstance(queries, dict) else queries,
                                            base['budget_request'].get('releases'), doc['start'], doc['end'])
        if issue:
            prompt, options = issue
            return 'prompt', prompt, (*options, payout_input.CLEAR)
    scoped = set(scope['terms']) | {row['action'] for row in scope.get('changes', ())} | (set(refund_delays) - {'all'})
    if scoped - set(keys):
        return 'prompt', '이 시행안에 포함된 조치의 예약 조건을 알려주세요.', ()
    prompt, options, _ = prompt_terms(scope, keys, costs)
    if prompt:
        return 'prompt', prompt, options
    budget = scope.get('budget', {})
    amount = None
    target = budget.get('target') if budget.get('mode') == 'minimum' else None
    ordinary = budget.get('max_ordinary') if target is not None else None
    if budget:
        if budget['mode'] == 'minimum' and target is None:
            return 'prompt', '고농도일 최소 대응일과 평상시 대응 상한을 알려주세요.', ()
        amount, issue = checked_amount(base, budget)
        if issue:
            return 'prompt', *issue
    terms = {key: Terms(value['lead_days'], value['hold_krw'],
                        value['hold_krw'] if value['refund_krw'] == 'full' else value['refund_krw'],
                        full_refund=value['refund_krw'] == 'full',
                        refund_delay_days=refund_delays.get(key, refund_delays.get('all', 0)))
             for key, value in scope['terms'].items()}
    from clicomap.reporting.forecast_pause_review import matches

    saved_pause = scope.get('pause_reference')
    pause_available = matches(doc, saved_pause)
    focus = scope.get('focus_date')
    pause_view = scope.get('pause_view')
    if pause_view and not pause_available:
        return 'prompt', '같은 지역과 기간의 기존 결과에서 운영 중단 일정을 먼저 바꿔 주세요.', (SUMMARY,)
    notice = None
    notice_search = None
    if query := scope.get('notice_query'):
        if unknown := {row['action'] for row in notice_input.queries(query)} - set(keys):
            labels = ' · '.join(RESPONSE_ACTIONS[action] for action in sorted(unknown))
            return 'prompt', f'{labels}는 이 시행안에 없습니다. 포함된 조치의 중단 공지를 지정해 주세요.', (SUMMARY,)
        if focus and scope.get('notice_focus_action') not in (None, *keys):
            return 'prompt', '이 시행안에 포함된 조치의 날짜별 판단을 확인할 수 있습니다.', ()
        try:
            window = doc['start'], doc['end']
            notice = normalize_notices(notice_input.resolve(query, *window), costs, *window)
            if search := scope.get('notice_search_query'):
                notice_search = notice_search_input.resolve(search, notice, window, target=target, max_ordinary=ordinary)
        except ValueError as exc:
            return 'prompt', str(exc), (SUMMARY,)
    try:
        changes = revision_input.normalized(scope.get('changes', ()), terms, doc['start'], doc['end'])
        notice_budget = scope.get('notice_budget') if notice_search is not None else None
        notice_edge = scope.get('notice_budget_edge') if notice_budget is not None else None
        fixed_case = 'notice_case_amount' in scope
        case_amount = scope.get('notice_case_amount')
        result = reporting.compare(doc, base, terms, recheck=scope['recheck'], amount=amount,
                                   target=None if fixed_case else target, max_ordinary=None if fixed_case else ordinary,
                                   changes=changes, payout_moves=moves, pause_reference=saved_pause if pause_view else None,
                                   notice=notice, notice_search=notice_search, notice_budget=notice_budget,
                                   notice_case_amount=case_amount, keep_notice_trace=fixed_case)
    except ValueError as exc:
        return 'prompt', str(exc), (CLEAR_CHANGES,) if scope.get('changes') else ()
    if notice_search is not None and scope.get('notice_search_models'):
        from clicomap.reporting.forecast_advance_models import build

        try:
            result['notice_search'] = build(doc, base, result, notice_search=notice_search, notice_budget=notice_budget,
                                            notice_edge=notice_edge, notice_case_amount=case_amount,
                                            keep_notice_trace=fixed_case)
        except ValueError as exc:
            return 'prompt', str(exc), (edge_input.BACK,) if notice_edge is not None else (notice_search_input.BASELINE,)
    elif notice_edge is not None:
        review = result['notice_search']
        try:
            review['budget_edge'] = reporting.explain_notice_edge(doc, {None: base}, result, review, notice_edge)
        except ValueError as exc:
            return 'prompt', str(exc), (edge_input.BACK,)
    if notice_budget is not None and scope.get('notice_forecast_evidence'):
        review = result['notice_search']
        if 'forecast_evidence' not in review:
            from clicomap.reporting.forecast_advance_models import forecast_evidence

            try:
                review['forecast_evidence'] = forecast_evidence(doc, base, result)
            except ValueError as exc:
                return 'prompt', str(exc), (edge_input.BACK,)
        review['show_forecast_evidence'] = True
    if notice_search is not None and fixed_case:
        result['notice_day_context'] = dict(plan=base['plan_id'], action_clocks=base['action_clocks'],
                                            action_models=base['action_models'], rules=base['variants'][reporting.CUSTOM]['rules'])
        result['notice_search']['observations'] = {row['date']: (row['observed'], row['observed_event'])
                                                  for row in base['variants'][reporting.CUSTOM]['daily']}
    if notice_search is not None and scope.get('notice_search_diagnosis'):
        result['notice_search']['diagnosis'] = True
    if pause_available:
        result['pause_available'] = True
    if focus:
        dates = sorted({row['day'] for row in result['methods'][reporting.ADVANCE]['rows']
                        if row['day'] == focus or row['day'][5:] == focus})
        if len(dates) != 1:
            prompt = '해당 날짜의 비교 기록이 없습니다.' if not dates else '어느 해의 시행일인지 알려주세요.'
            return 'prompt', prompt, tuple(f'{day} 근거 보기' for day in dates)
        result['focus'] = dates[0]
    notice_models = notice and scope.get('notice_models')
    if notice_models or (not focus and (scope.get('model_review') or pause_view == 'models')):
        from clicomap.reporting.forecast_advance_models import build

        try:
            result['model_review'] = build(doc, base, result, pause_reference=saved_pause if pause_view == 'models' else None)
            if notice_models and focus:
                result['model_review'].update(focus=result['focus'], focus_action=scope.get('notice_focus_action'))
        except ValueError as exc:
            return 'prompt', str(exc), (SUMMARY,)
    return 'advance', result, ()


def _gap_words(row):
    parts = []
    if row['high_gap']:
        parts.append(f'고농도 {row["high_gap"]}일 부족')
    if row['ordinary_excess']:
        parts.append(f'평상시 {row["ordinary_excess"]}일 초과')
    return ', '.join(parts)


def summarize(result):
    if search := result.get('notice_search'):
        from clicomap.reporting.forecast_notice_search import OBJECTIVES, diagnostic_case

        count, feasible = len(search['rows']), search['feasible']
        models = len(search.get('models', ()))
        common = f'{models}개 예보 모두에서 ' if models else ''
        if edge := search.get('budget_edge'):
            from clicomap.reporting.forecast_notice_budget_edge import summary

            return summary(edge)
        if search.get('show_forecast_evidence'):
            compared = len({row['model'] for row in search['forecast_evidence']['rows']})
            return (f'{compared}개 예보를 같은 날짜의 관측과 비교했습니다. '
                    '자료 시점별 평균오차, 예측 범위의 포함률, 경보 미탐·오탐과 추론시간을 결과에서 볼 수 있습니다.')
        if budget := search.get('budget_review'):
            minimum = budget['minimum']
            if minimum is None:
                structural = sum(case['structural'] for case in budget['cases'])
                detail = (f'그중 {structural}개는 운영일과 발동 기준에서 가능한 고농도 대응일이 목표보다 적습니다.'
                          if structural else '날짜 조합별 예산 구간을 결과에서 확인할 수 있습니다.')
                return (f'총예산 {budget["lower"]:,}원부터 {budget["upper"]:,}원까지 비교했습니다. '
                        f'{common}목표를 충족하는 조합이 없습니다. {detail}')
            return (f'{common}목표를 충족하는 최소 총예산은 {minimum:,}원입니다. '
                    f'검토 범위에서 {budget["feasible"]}개 조합에 목표를 충족하는 예산 구간이 있습니다.')
        if search.get('diagnosis'):
            index = diagnostic_case(search)
            row = search['rows'][index]
            if row['feasible']:
                return f'검토한 조합 {count}개 모두 {common}목표를 충족했습니다.'
            if models:
                from clicomap.reporting.forecast_action_rule_replay import short_model

                reasons = [f'{short_model(model)} {_gap_words(item)}' for model, item in row['by_model'].items()
                           if not item['feasible']]
            else:
                reasons = [_gap_words(row)]
            return (f'{count}개 중 {feasible}개가 {common}목표를 충족했습니다. '
                    f'조합 {index + 1}의 차이는 ' + ' · '.join(reasons) + '입니다.')
        if not feasible:
            message = f'지정한 공지일 조합 {count}개 중 {common}대응 조건을 충족한 조합이 없습니다.'
            options = search['relaxations']
            if len(options) == 1:
                row = options[0]
                edits = []
                if row['high_gap']:
                    edits.append(f'고농도 최소 대응을 {row["min_high"]}일로 낮추고')
                if row['ordinary_excess']:
                    edits.append(f'평상시 대응 상한을 {row["max_ordinary"]}일로 높이고')
                limits = ' '.join(edits).removesuffix('고')
                return f'{message} {limits}면 같은 후보 중 {row["count"]}개가 조건을 충족합니다.'
            return f'{message} 조건 조정 화면에서 최소 변경안 {len(options)}개를 비교할 수 있습니다.'
        objective = search['settings'].objective
        if objective is None:
            return f'공지일 조합 {count}개를 비교했습니다. {common}조건을 충족한 조합은 {feasible}개입니다.'
        row = search['rows'][0]
        if models:
            return (f'{count}개 중 {feasible}개가 {common}조건을 충족했습니다. '
                    f'{OBJECTIVES[objective]} 기준으로 동률인 조합은 {search["tied"]}개입니다. '
                    f'첫 조합에서 예보별 고농도 대응은 최소 {row["high"]}일이고 취소 비용은 최대 {row["fee_krw"]:,}원입니다.')
        return (f'{count}개 중 {feasible}개가 조건을 충족했습니다. {OBJECTIVES[objective]} 기준의 조합은 {search["tied"]}개입니다. '
                f'첫 조합은 고농도 {row["high"]}일, 평상시 {row["ordinary"]}일에 대응하고 취소 비용은 {row["fee_krw"]:,}원입니다.')
    if review := result.get('model_review'):
        if day := review.get('focus'):
            action = RESPONSE_ACTIONS.get(review.get('focus_action'), '')
            subject = f'{day} {action}'.strip()
            return f'{subject}의 예보값과 예약·취소 판단을 나란히 표시했습니다. 확정 당시 잔액과 환급일도 확인할 수 있습니다.'
        counts = ', '.join(f'{row["label"]} {row["after"]["high"]}일' for row in review['rows'])
        if review.get('notices'):
            return (f'같은 공지·지급·예약 조건에서 지정일 공지 시 고농도 대응은 {counts}입니다. '
                    '예보별 취소 비용과 예측 오차는 결과에서 따로 확인할 수 있습니다.')
        period = '중단 변경 후 ' if review.get('pause_changed') else ''
        return (f'같은 총예산 {review["amount"]:,}원과 지급 조건에서 {period}고농도 대응은 {counts}입니다. '
                '평상시 대응과 집행액, 고농도일 예측 오차·범위는 결과에서 함께 볼 수 있습니다.')
    if notice := result.get('notice_review'):
        from clicomap.reporting.forecast_notice_review import DATED, EARLY, matches_day

        if day := result.get('focus'):
            cancelled = [group['dated'] for group in notice['rows'] if matches_day(group, day)
                         and group['dated']['status'] == 'notice_cancelled']
            if not cancelled:
                return f'{day}의 조치 판정과 날짜별 잔액을 열었습니다.'
            amounts = ' · '.join(f'{RESPONSE_ACTIONS[row["action"]]} 예약금 {row["hold_krw"]:,}원, '
                                 f'환급 {row["refund_krw"]:,}원'
                                 + (f' ({row["refund_credit_day"]})' if row.get('refund_credit_day') else '')
                                 for row in cancelled)
            return f'{day}의 예약 취소 내역입니다. {amounts}.'
        early, dated = (notice['stats'][label]['high'] for label in (EARLY, DATED))
        count = len(notice['notices'])
        scope = f'중단 공지 {count}건을 함께 적용하면, ' if count > 1 else ''
        return (f'{scope}예약 전에 알았으면 고농도 {early}일, 지정일에 알렸으면 {dated}일에 대응합니다. '
                f'지정일 공지로 이미 잡힌 예약 {notice["cancelled"]}건을 취소했고 '
                f'환급을 뺀 취소 비용은 {notice["retained"]:,}원입니다.')
    if pause := result.get('pause_review'):
        if day := result.get('focus'):
            changed = [row for row in pause['changed'] if row['after']['day'] == day]
            if not changed:
                return f'{day}에는 중단 일정 변경 전후에 확정·시행 판정과 집행액이 같았습니다.'
            costs = ' · '.join(f'{RESPONSE_ACTIONS[row["after"]["action"]]} '
                               f'{row["before"]["spent_krw"]:,}원 → {row["after"]["spent_krw"]:,}원' for row in changed)
            return f'{day}의 전후 판정과 순집행액을 열었습니다. {costs}입니다.'
        before, after = pause['before'], pause['after']
        return (f'중단 일정 변경 전후로 고농도 대응은 {before["high"]}일에서 {after["high"]}일, '
                f'순집행액은 {before["spent_krw"]:,}원에서 {after["spent_krw"]:,}원으로 계산됐습니다. '
                '조치별 차이와 달라진 날짜를 결과에서 볼 수 있습니다.')
    b = result['methods'][reporting.ADVANCE]
    if day := result.get('focus'):
        if result.get('payout_moves'):
            return f'{day}의 재원별 지급과 확정 당시 잔액을 비교했습니다.'
        rows = [row for row in b['rows'] if row['day'] == day and 'decision_available_krw' in row]
        detail = ' '.join(
            f'{RESPONSE_ACTIONS[row["action"]]}의 {row["decision_day"]} 확정 전 사용 가능액은 '
            f'{row["decision_available_krw"]:,}원, 확보한 예약금은 {row["hold_krw"]:,}원, '
            + (f'환급 예정액은 {row["refund_krw"]:,}원이며 입금 예정일은 {row["refund_credit_day"]}입니다.'
               if row.get('refund_credit_day') else '환급 예정액은 0원입니다.')
            for row in rows)
        return f'{day}의 확정·시행 내역을 열었습니다. {detail}'.strip()
    if result['target'] is not None:
        if result['changes'] or result['refund_delays'] or result.get('payout_moves'):
            minima = [(label, f'{row["intervals"][0][0]:,}원' if row['intervals'] else '목표 미충족')
                      for label, row in result['methods'].items()]
            return '목표를 충족하는 최소 예산은 ' + ', '.join(
                f'{method_label(label, result)} {amount}' for label, amount in minima) + '입니다.'
        minima = [f'{row["intervals"][0][0]:,}원' if row['intervals'] else '검토 범위에서 목표 미충족'
                  for row in (result['methods'][reporting.ON_DAY], b)]
        return f'목표를 충족하는 최소 예산은 시행일 결정 {minima[0]}, 사전 확정 {minima[1]}입니다.'
    if moves := result.get('payout_moves'):
        counts = ', '.join(f'{method_label(label, result)} {row["high"]}일' for label, row in result['methods'].items())
        if len(moves) > 1:
            return (f'같은 예산 {result["amount"]:,}원에서 지급일 {len(moves)}건을 함께 비교했습니다. '
                    f'고농도 대응은 {counts}입니다. 결과의 지급일 상세에서 각 재원과 날짜를 볼 수 있습니다.')
        move = moves[0]
        if not move['amount_krw']:
            return f'현재 예산에서 선택한 지급액은 0원입니다. 고농도 대응은 {counts}입니다.'
        return (f'같은 예산 {result["amount"]:,}원에서 {move["amount_krw"]:,}원의 지급일을 '
                f'{move["source"]}에서 {move["target"]}로 바꿔 비교했습니다. 고농도 대응은 {counts}입니다.')
    if result['refund_delays']:
        immediate = result['methods'][reporting.IMMEDIATE_REFUND]
        pending = b['pending_refund_krw']
        return (f'같은 예산 {result["amount"]:,}원에서 당일 환급은 고농도일 {immediate["high"]}일, '
                f'지연 환급은 {b["high"]}일에 대응했습니다. 분석 종료일까지 입금된 환급은 '
                f'{b["refunded_krw"]:,}원이고, 입금 대기 금액은 {pending:,}원입니다.')
    if result['changes']:
        before = result['methods'][reporting.UNCHANGED]
        return (f'같은 예산 {result["amount"]:,}원에서 기존 예약 조건은 고농도일 {before["high"]}일, '
                f'조건 변경안은 {b["high"]}일에 대응했습니다. 취소 뒤 남은 비용은 '
                f'{before["cancellation_cost_krw"]:,}원에서 {b["cancellation_cost_krw"]:,}원으로 바뀌었습니다.')
    a = result['methods'][reporting.ON_DAY]
    return (f'같은 예산 {result["amount"]:,}원에서 시행일 결정은 고농도일 {a["high"]}일, '
            f'사전 확정은 {b["high"]}일 대응했습니다. 사전 확정에서 반환된 예약금은 {b["refunded_krw"]:,}원, '
            f'취소 뒤 남은 비용은 {b["cancellation_cost_krw"]:,}원입니다.')


def method_label(method, value):
    if moves := value.get('payout_moves'):
        if method == reporting.ADVANCE:
            return '기존 일정'
        if method in reporting.MOVED_METHODS and any(row['source'] < row['target'] for row in moves):
            return '지급일만 변경' if method == reporting.EARLY_PAYMENT else '지급일 변경 + 당일 환급'
    if method != reporting.ADVANCE:
        return method
    if value['refund_delays']:
        return '지연 환급 적용'
    return '조건 변경 적용' if value['changes'] else method
