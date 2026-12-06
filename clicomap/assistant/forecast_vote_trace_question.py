"""Read questions about dates lost or gained when only the budget changes."""
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_vote_budget import AGREEMENT
from clicomap.reporting.forecast_vote_budget_trace import financial_losses, previous_amount, trace_budget_change

from .extraction_grounding import MONEY_NUM
from .forecast_policy_budget_question import _same_budget_request


OPEN = '예산별 날짜 차이 보기'
BACK = '예산 금액 비교로 돌아가기'
ASK = ('날짜별로 비교할 두 예산을 알려주세요. 예를 들어 “2억 8,400만 원과 2억 8,800만 원을 '
       '날짜별로 비교해줘”라고 적을 수 있습니다.')


def _pair(text, *, allow_bare=False):
    money = rf'{MONEY_NUM}\s*(?:원|억)'
    action = (r'(?:날짜별|일별|바뀐\s*날|빠진\s*날|대응\s*일정)(?:로|로는|을|를)?\s*'
              r'(?:비교해\s*줘|보여\s*줘|알려\s*줘|비교|확인해\s*줘)')
    tail = rf'(?:{action})?' if allow_bare else action
    match = re.fullmatch(rf'(?:예산\s*)?(?P<before>{money})\s*(?:과|와|에서|대비|→)\s*(?P<after>{money})\s*'
                         rf'(?:으로|로|을|를)?\s*(?:바꿨을\s*때|바꾸면)?\s*{tail}[?!.]?', text)
    if not match:
        return None
    amounts = [_same_budget_request(match[key], allow_reply=True) or {} for key in ('before', 'after')]
    if any(type(item.get('amount')) is not int for item in amounts):
        return []
    return [item['amount'] for item in amounts]


def requested(text, prior):
    query = re.sub(r'^(?:그럼|그러면)\s*', '', text.strip())
    picked = re.match(r'(?P<kind>단독\s*예보|합의(?:\s*방식)?)(?:에서|의|은|는)\s*', query)
    method = prior.get('trace', {}).get('method', AGREEMENT)
    if picked:
        method = 'single' if picked['kind'].startswith('단독') else AGREEMENT
        query = query[picked.end():]
    amounts = _pair(query, allow_bare=bool(prior.get('trace')))
    if amounts is not None:
        return dict(basis='pair' if amounts else 'choose', method=method, amounts=amounts)
    if re.fullmatch(r'최소\s*예산과\s*(?:지금|현재)\s*(?:금액|예산)(?:을|의\s*차이를)?\s*'
                    r'날짜별(?:로)?\s*(?:비교해\s*줘|보여\s*줘)[?!.]?', query):
        return dict(basis='minimum', method=method)
    if query == OPEN or re.fullmatch(
        r'(?:왜\s*)?(?:예산(?:을|이)?\s*(?:늘렸는데|늘었는데|늘었지만|더\s*많은데)\s*(?:왜\s*)?)?'
        r'(?:고농도일\s*)?대응(?:일|일수)?(?:이|은|을)?\s*(?:줄었|줄어들었)(?:어|어요|나요|는지\s*알려\s*줘)[?!.]?', query
    ):
        amount = prior.get('amount', {}) if prior.get('mode') == 'fixed' else {}
        valid = amount and amount.get('reference') != 'choose' and not amount.get('invalid')
        return dict(basis='prior' if valid else 'choose', method=method)
    return None


def resolve(doc, vote, comparison, amount, reference, selection):
    method = reference if selection['method'] == 'single' else AGREEMENT
    if selection['basis'] == 'pair':
        amounts = selection['amounts']
    else:
        if amount is None:
            raise ValueError(ASK)
        before = previous_amount(comparison['methods'][method], amount, minimum=selection['basis'] == 'minimum')
        amounts = [before, amount]
    return trace_budget_change(doc, vote, comparison, method, amounts)


def summarize(trace):
    old, new = trace['old'], trace['new']
    first, second = trace['amounts']
    reply = (f'{trace["label"]}에서 예산 {first:,}원과 {second:,}원을 비교했습니다. '
             f'고농도일 대응은 {old["events_served"]}일에서 {new["events_served"]}일로 바뀌었고, '
             f'추가 대응 {len(trace["gains"])}일과 빠진 대응 {len(trace["losses"])}일이 있었습니다.')
    losses = financial_losses(trace)
    for loss, action, _ in losses[:2]:
        balances = loss['after']['action_cash'][action]
        label = RESPONSE_ACTIONS[action]
        reply += (f' {loss["date"]} {label}에는 {balances["cost_krw"]:,}원이 필요했지만 '
                  f'그 조치에 쓸 수 있었던 금액은 {balances["available_krw"]:,}원이었습니다.')
    if losses:
        earlier = losses[0][2]
        if earlier:
            delta = earlier['after']['spent_krw'] - earlier['before']['spent_krw']
            reply += f' 앞선 {earlier["date"]}에 집행액이 {delta:,}원 늘어난 기록이 있습니다.'
    return reply
