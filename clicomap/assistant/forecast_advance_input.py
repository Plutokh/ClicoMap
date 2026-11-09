"""Ground advance contract terms in an existing archived action comparison."""
import re

from clicomap.planning.forecast_advance_commitment import Terms
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting import forecast_advance_commitment as reporting

from .extraction_grounding import MONEY_NUM
from .forecast_replay_actions import ACTION_PATTERN, read_cost
from .forecast_vote_budget_question import requested as requested_budget


OPEN = '사전 확정·환급 비교'
RECHECK = '시행일에 전날 관측 예보로 재확인'
KEEP = '확정 후 예보를 다시 확인하지 않음'
MINIMUM = '사전 확정 최소 예산'
SUMMARY = '사전 확정 결과'
PAYMENT_NOTE = ('확정일에는 예약금을 차감하고 시행일에는 남은 비용을 지급합니다. '
                '재확인이나 잔액 부족으로 취소되면 지정한 금액이 시행일에 돌아옵니다.')
_LEADS = {'시행일': 0, '전날': 1, '하루전': 1, '이틀전': 2, '1일전': 1, '2일전': 2}
_AMOUNT = rf'{MONEY_NUM}\s*원'
_LEAD = r'시행일|전날|하루\s*전|이틀\s*전|[0-9]{1,3}\s*일\s*전'
_FIELDS = re.compile(
    rf'(?:(?P<lead>{_LEAD})(?:에)?\s*확정|'
    rf'예약금(?:은|을|으로)?\s*(?P<hold>{_AMOUNT})|'
    rf'(?:취소\s*(?:시|때|하면)\s*)?(?:환급액(?:은|으로)?\s*(?P<refund>{_AMOUNT})|'
    rf'(?P<paid>{_AMOUNT})(?:을|를)?\s*환급|(?P<full>전액\s*환급)|(?P<none>환급\s*없음)))'
)
_ACTION_PREFIX = re.compile(r'^(?:사전\s*확정(?:\s*조건)?\s*[:：]\s*)?')
_ENDING = re.compile(r'(?:(?:하고|그리고|으로|로|씩)\s*)?(?:비교해\s*줘(?:요)?|검토해\s*줘(?:요)?|비교)?[.?!。！？]?')
_KEYS = ('lead_days', 'hold_krw', 'refund_krw')
_RECHECK_REPLY = re.compile(r'시행일(?:에)?\s*전날\s*관측(?:\s*예보)?(?:로)?\s*재확인'
                            r'(?:하고\s*(?:경보\s*)?기준\s*미달(?:이면|\s*시)\s*취소)?')
_KEEP_REPLY = re.compile(r'(?:확정\s*후\s*)?예보(?:를)?\s*(?:다시\s*)?확인하지\s*않(?:음|아도\s*돼|을게요)')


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
    return fields if fields and _ENDING.fullmatch(remaining) else None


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
    if action is None or not re.search(r'확정|예약금|환급', tail):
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


def split_opening(text, segments):
    """Extract anchored contract fragments before they reach the ordinary budget parser."""
    terms, remainder, check = {}, [], set()
    active = None
    requested_finance = False
    for raw, masked, separator in segments:
        clause = masked.strip()
        action, tail = _actor(clause)
        if clause.rstrip('.!?。！？') == OPEN:
            requested_finance = True
        elif (option := _recheck(clause)) is not None:
            check.add(option)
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
        else:
            remainder.append(raw + separator)
            active = None
        if re.search(r'[;；\r\n]', separator) or re.search(r'[.?!。！？]\s*$', clause):
            active = None
    if not requested_finance:
        return None, text
    result = dict(terms={key: _grounded(value) for key, value in terms.items()}, budget={})
    if len(check) == 1:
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
    return None, (), None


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
            return {**previous, 'focus_date': None, 'issue': None}
        prior = scope.get('budget', {})
        return dict(terms={}, budget=prior if prior.get('mode') == 'fixed' else {})
    if previous is None:
        return None
    if (recheck := _recheck(text)) is not None:
        return {**previous, 'recheck': recheck, 'focus_date': None, 'issue': None}
    if text == MINIMUM:
        return {**previous, 'budget': {**previous.get('budget', {}), 'mode': 'minimum'}, 'focus_date': None, 'issue': None}
    if text == SUMMARY:
        return {**previous, 'focus_date': None, 'issue': None}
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
            return {**previous, 'budget': budget, 'focus_date': None, 'issue': None}
    return None


def resolve(doc, base, scope, checked_amount):
    if scope.get('issue'):
        return 'prompt', scope['issue'], ()
    keys = base['actions']
    costs = {action['action']: action['daily_cost_krw'] for action in base['budget_request']['actions']}
    if set(scope['terms']) - set(keys):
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
                        value['hold_krw'] if value['refund_krw'] == 'full' else value['refund_krw'])
             for key, value in scope['terms'].items()}
    result = reporting.compare(doc, base, terms, recheck=scope['recheck'], amount=amount, target=target, max_ordinary=ordinary)
    focus = scope.get('focus_date')
    if focus:
        dates = sorted({row['day'] for row in result['methods'][reporting.ADVANCE]['rows']
                        if row['day'] == focus or row['day'][5:] == focus})
        if len(dates) != 1:
            prompt = '해당 날짜의 비교 기록이 없습니다.' if not dates else '어느 해의 시행일인지 알려주세요.'
            return 'prompt', prompt, tuple(f'{day} 근거 보기' for day in dates)
        result['focus'] = dates[0]
    return 'advance', result, ()


def summarize(result):
    a, b = (result['methods'][key] for key in (reporting.ON_DAY, reporting.ADVANCE))
    if day := result.get('focus'):
        rows = [row for row in b['rows'] if row['day'] == day and 'decision_available_krw' in row]
        detail = ' '.join(
            f'{RESPONSE_ACTIONS[row["action"]]}의 {row["decision_day"]} 확정 전 사용 가능액은 '
            f'{row["decision_available_krw"]:,}원, 확보한 예약금은 {row["hold_krw"]:,}원, '
            f'돌려받은 금액은 {row["refund_krw"]:,}원입니다.' for row in rows)
        return f'{day}의 확정·시행 내역을 열었습니다. {detail}'.strip()
    if result['target'] is not None:
        minima = [f'{row["intervals"][0][0]:,}원' if row['intervals'] else '검토 범위에서 목표 미충족' for row in (a, b)]
        return f'목표를 충족하는 최소 예산은 시행일 결정 {minima[0]}, 사전 확정 {minima[1]}입니다.'
    return (f'같은 예산 {result["amount"]:,}원에서 시행일 결정은 고농도일 {a["high"]}일, '
            f'사전 확정은 {b["high"]}일 대응했습니다. 사전 확정에서 반환된 예약금은 {b["refunded_krw"]:,}원, '
            f'취소 뒤 남은 비용은 {b["cancellation_cost_krw"]:,}원입니다.')
