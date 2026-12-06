"""Read a budget question within an existing forecast-agreement comparison."""
import re

from clicomap.reporting.forecast_vote_budget import (
    AGREEMENT, budget_domain, outcome_at_budget, outcome_status, resolve_amount, review_vote_budgets,
)

from . import forecast_vote_trace_question as trace_question
from .forecast_policy_budget_question import CONFIRM_LAST, CONFIRM_SHARED, _same_budget_request, requested_budget


OPEN = '합의와 단독 예보의 최소 예산 비교'
RETURN = '합의 대응일과 집행액 보기'
_TARGET = '고농도일에 최소 며칠 대응할까요? 평상시 대응 상한도 함께 정할 수 있습니다. 예를 들어 “고농도일 5일 이상, 평상시 최대 12일”이라고 답해 주세요.'
_AMOUNT = '어느 금액으로 비교할까요? 예산을 원 단위로 적거나 현재 예산 한도를 선택해 주세요.'
CAP = '현재 예산 한도'


def requested(text, previous):
    prior = previous or {}
    query = text.strip()
    if query in (CONFIRM_LAST, CONFIRM_SHARED) and prior:
        return {**prior, 'confirm_funding' if query == CONFIRM_SHARED else 'confirm_last': True}
    if query == trace_question.BACK and prior.get('trace'):
        return {key: value for key, value in prior.items() if key != 'trace'}
    if trace := trace_question.requested(query, prior):
        return {**(prior or {'mode': 'fixed', 'amount': {'reference': 'cap'}}), 'trace': trace}
    base = {key: value for key, value in prior.items() if key != 'trace'}
    if query == OPEN or re.fullmatch(
        r'(?:(?:그럼|그러면|지금\s*조건에서|이\s*조건으로|합의\s*방식의)\s*)?최소\s*(?:총\s*)?예산(?:을|이|은)?\s*'
        r'(?:얼마(?:야|인가요)|비교해\s*줘|계산해\s*줘|알려\s*줘)[?!.]?', query):
        return {**base, 'mode': 'minimum'}
    inherited = {'budget_goal': True, 'target': prior.get('target'), 'max_ordinary': prior.get('max_ordinary')} if prior else None
    cleaned = re.sub(r'^합의(?:\s*방식)?(?:으로|에서|의)\s*', '', query)
    goal = requested_budget(cleaned, inherited)
    if goal and goal.get('target') is not None and not any(
        goal.get(key) for key in ('forecast_sets', 'budget_rules', 'compare_top_up', 'all_methods')
    ):
        mode = 'minimum' if '예산' in cleaned or not prior else prior['mode']
        scope = base if '예산' in cleaned else prior
        return {**scope, 'mode': mode, 'target': goal['target'], 'max_ordinary': goal['max_ordinary']}
    if re.fullmatch(r'합의(?:\s*방식)?(?:의)?\s*최소\s*예산(?:을|으로)\s*(?:단독(?:\s*예보)?(?:도|에|에다)?\s*)?'
                    r'(?:돼|어때|적용해\s*줘|비교해\s*줘)[?!.]?', query):
        return {**base, 'mode': 'fixed', 'amount': {'reference': 'agreement_minimum'}, 'needs_target': True}
    awaiting = prior.get('mode') == 'fixed' and prior.get('amount', {}).get('reference') == 'choose'
    pair = r'(?:합의(?:\s*방식)?와\s*단독(?:\s*예보)?|두\s*방식)'
    normalized = re.sub(rf'^{pair}(?:를|을|에)?\s*(?=같은|현재)', '두 조합에 ', query)
    normalized = re.sub(pair, '두 조합', normalized)
    normalized = re.sub(r'같은\s*금액', '같은 예산', normalized)
    amount = {'reference': 'cap'} if query == CAP else _same_budget_request(normalized, allow_reply=awaiting)
    if amount is not None and amount.get('reference') not in ('A', 'B'):
        needs = bool(re.search(r'목표|돼|될까|가능', query)) or awaiting and prior.get('needs_target', False)
        return {**base, 'mode': 'fixed', 'amount': amount, 'needs_target': needs}
    return None


def resolve(result, settings, *, doc=None, reference=None):
    mode = settings['mode']
    target = settings.get('target')
    ordinary = settings.get('max_ordinary')
    trace = settings.get('trace')
    pair = trace['amounts'] if trace and trace['basis'] == 'pair' else None
    amount = settings.get('amount', {}) if mode == 'fixed' else {}
    if trace and trace['basis'] == 'minimum' and not amount:
        amount = {'reference': 'cap'}
    if trace and (trace['basis'] == 'choose' or pair is None and not amount):
        return 'prompt', trace_question.ASK, ()
    if pair is None and mode == 'fixed' and amount.get('reference') == 'choose':
        return ('prompt', trace_question.ASK, ()) if trace else ('prompt', _AMOUNT, (CAP,))
    if pair is None and target is None and (mode == 'minimum' or settings.get('needs_target') or trace and trace['basis'] == 'minimum'):
        return 'prompt', _TARGET, ()
    request = result['budget_request']
    lower, cap, final = budget_domain(request)
    if pair is not None and (len(pair) != 2 or any(type(item) is not int or not lower <= item <= cap for item in pair)):
        return 'prompt', f'저장된 지급 조건의 범위인 {lower:,}원부터 {cap:,}원 사이에서 두 금액을 알려주세요.', ()
    if pair is not None and pair[0] == pair[1]:
        return 'prompt', '날짜별 차이를 보려면 서로 다른 두 금액을 알려주세요.', ()
    if pair is None and mode == 'fixed' and not amount.get('reference'):
        chosen = amount.get('amount')
        if type(chosen) is not int:
            return 'prompt', '비교할 예산을 0원 이상의 정수 금액으로 알려주세요.', ()
        if not lower <= chosen <= cap:
            return 'prompt', f'앞선 지급액과 전용 재원을 유지하면 {lower:,}원부터 {cap:,}원까지 비교할 수 있습니다.', (CAP,)
    vary = cap != lower and (trace is not None or amount.get('reference') != 'cap' and amount.get('amount') != cap)
    if vary and request.get('funding') and not settings.get('confirm_funding'):
        prompt = ('전용 재원과 앞선 공통 지급액을 유지하고 마지막 공통 지급액만 조정할까요?' if final else
                  '전용 재원과 공통 보충 규칙을 유지하고 공통 예산만 조정할까요?')
        return 'prompt', prompt, (CONFIRM_SHARED,)
    if vary and final and not request.get('funding') and not settings.get('confirm_last'):
        return 'prompt', '앞선 지급액과 모든 지급일을 유지하고 마지막 지급액만 조정할까요?', (CONFIRM_LAST,)
    try:
        comparison = review_vote_budgets(result, target, ordinary)
        selected = resolve_amount(comparison, amount) if amount and pair is None else None
        value = dict(vote=result, comparison=comparison, amount=selected)
        if trace:
            if doc is None or reference is None:
                raise ValueError('날짜별 차이를 확인하려면 저장된 예보 대응 기록이 필요합니다.')
            value['trace'] = trace_question.resolve(doc, result, comparison, selected, reference, trace)
    except ValueError as exc:
        return 'prompt', str(exc), ()
    return 'budget', value, ()


def summarize(value, reference):
    if value.get('trace'):
        return trace_question.summarize(value['trace'])
    comparison = value['comparison']
    methods = comparison['methods']
    target, ordinary = comparison['target'], comparison['max_ordinary']
    amount = value['amount']
    vote = methods[AGREEMENT]
    single = methods[reference]
    if amount is not None:
        responses = []
        for method in (vote, single):
            outcome = outcome_at_budget(method, amount)
            status = f' ({outcome_status(outcome, target, ordinary)})' if target is not None else ''
            responses.append(f'{method["label"]}에서 고농도일 {outcome.events}일, 평상시 {outcome.ordinary}일에 대응합니다{status}.')
        return f'같은 예산 {amount:,}원에서 ' + ' '.join(responses)
    responses = []
    for method in (vote, single):
        intervals = method['intervals']
        if intervals:
            lower, upper = intervals[0]
            extra = f', 첫 충족 구간의 상한은 {upper:,}원' if lower != upper else ''
            responses.append(f'{method["label"]}의 최소 예산은 {lower:,}원{extra}입니다.')
        else:
            responses.append(f'{method["label"]}은 현재 범위에서 목표를 충족하는 예산이 없습니다.')
    return ' '.join(responses)
