"""Compare one agreement and one saved single forecast on the same amount."""
from .forecast_episode_response import build
from .forecast_vote_budget import AGREEMENT, agreement_label
from .forecast_vote_budget_trace import replay_budget_amounts


def compare(doc, vote, reference, budget=None):
    amount = vote['budget'] if budget is None else budget['amount']
    names = {AGREEMENT: agreement_label(vote), reference: vote['baselines'][reference]['label'].split('·', 1)[0].strip()}
    if amount is None:
        raise ValueError('고농도 흐름은 비교할 예산 한 금액을 정한 뒤 확인할 수 있습니다.')
    if amount == vote['budget']:
        days = {AGREEMENT: vote['daily'], reference: vote['baselines'][reference]['daily']}
    else:
        days = {method: replay_budget_amounts(doc, vote, budget['comparison'], method, [amount])[0][1]
                for method in names}
    observed = _observations(days[AGREEMENT])
    if observed != _observations(days[reference]) or any(len(rows) != len(observed) for rows in days.values()):
        raise ValueError('두 방식에 공통인 날짜와 관측값을 확인할 수 없습니다.')
    responded = {method: {row['date'] for row in rows if row['responded']} for method, rows in days.items()}
    return build(doc, observed, responded), names, amount


def _observations(rows):
    return {row['date']: (row['observed'], row['observed_event']) for row in rows}
