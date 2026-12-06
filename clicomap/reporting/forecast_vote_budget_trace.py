"""Explain matched dates on either side of a forecast-agreement budget change."""
from clicomap.planning.forecast_decision import replay_portfolio
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT

from .forecast_vote_budget import AGREEMENT, budget_domain, outcome_at_budget
from .forecast_vote_replay import _plan, _saved_frames


def adjusted_releases(request, amount):
    """Change only the last shared installment and preserve an explicitly staged zero."""
    lower, cap, final = budget_domain(request)
    if type(amount) is not int or not lower <= amount <= cap:
        raise ValueError(f'저장된 지급 조건에서는 {lower:,}원부터 {cap:,}원까지 비교할 수 있습니다.')
    releases = request.get('releases')
    if releases is None:
        return None
    adjusted = []
    for row in releases:
        change = amount - cap if row['account'] == SHARED_ACCOUNT and row['date'] == final else 0
        paid = row['amount_krw'] + change
        if paid < 0:
            raise ValueError('앞선 지급액과 전용 재원을 유지할 수 없는 예산입니다.')
        if paid:
            adjusted.append(dict(row, amount_krw=paid))
    if sum(row['amount_krw'] for row in adjusted) != amount:
        raise ValueError('총예산과 조정한 지급액이 일치하지 않습니다.')
    return adjusted


def previous_amount(method, amount, *, minimum=False):
    if minimum:
        intervals = method['intervals']
        if intervals:
            return intervals[0][0]
        raise ValueError('이 방식의 목표 충족 예산이 없습니다. 날짜별로 비교할 두 금액을 알려주세요.')
    current = outcome_at_budget(method, amount)
    for start, _, outcome in reversed(method['profile']):
        if start < amount and outcome.events > current.events:
            return start
    previous = [start for start, _ in method['intervals'] if start < amount]
    if previous and not any(start <= amount <= end for start, end in method['intervals']):
        return previous[-1]
    raise ValueError('현재보다 낮으면서 고농도일에 더 많이 대응한 예산을 찾지 못했습니다. 비교할 두 금액을 알려주세요.')


def _executed(row, actions):
    return tuple(key for key in actions if row['actions'][key] == 'responded')


def _paired_rows(before, after, actions):
    rows = []
    old_spent = new_spent = 0
    for old, new in zip(before, after, strict=True):
        for field in ('date', 'observed', 'observed_event', 'latest_observation_date', 'votes', 'forecast'):
            if old.get(field) != new.get(field):
                raise ValueError('두 금액의 계산이 같은 날짜, 관측값과 예보 조건을 사용하는지 확인해 주세요.')
        old_actions, new_actions = _executed(old, actions), _executed(new, actions)
        rows.append(dict(date=old['date'], observed=old['observed'], event=old['observed_event'],
                         before=old, after=new, old_actions=old_actions, new_actions=new_actions,
                         changed=old_actions != new_actions, previous_spend_delta=new_spent - old_spent))
        old_spent += old['spent_krw']
        new_spent += new['spent_krw']
    return rows


def replay_budget_amounts(doc, vote, comparison, method, amounts, *, record_cash=False):
    """Replay the requested amounts and check them against the certified intervals."""
    request = vote['budget_request']
    budgets = [(amount, adjusted_releases(request, amount)) for amount in amounts]
    _, _, actions, mode, funding, _, availability = _plan(doc, vote['plan_id'])
    if method == AGREEMENT:
        lead, *others = _saved_frames(doc, vote['models']).values()
        agreement = (others, vote['required'])
    else:
        lead = _saved_frames(doc, [method])[method]
        agreement = None
    records = []
    profile = comparison['methods'][method]
    for amount, releases in budgets:
        stats, daily = replay_portfolio(lead, doc['decision'], amount, vote['rule'], actions, mode, funding=funding,
            releases=releases, availability=availability, agreement=agreement, record_cash=record_cash,
            per_alert_budget_krw=request.get('per_alert_budget_krw'))
        point = outcome_at_budget(profile, amount)
        if (stats['events_served'], stats['non_events_served'], stats['spent_krw']) != (point.events, point.ordinary, point.spent):
            raise ValueError('예산 구간의 대응일과 일별 집행 원장이 일치하는지 확인해 주세요.')
        records.append((stats, daily))
    return records


def trace_budget_change(doc, vote, comparison, method, amounts):
    """Explain what changed between two amounts, including per-action cash."""
    start, end = amounts
    if start == end:
        raise ValueError('날짜별 차이를 보려면 서로 다른 두 금액을 알려주세요.')
    (old, before), (new, after) = replay_budget_amounts(doc, vote, comparison, method, amounts, record_cash=True)
    names = vote['actions']
    rows = _paired_rows(before, after, names)
    gains = [row for row in rows if row['event'] and not row['old_actions'] and row['new_actions']]
    losses = [row for row in rows if row['event'] and row['old_actions'] and not row['new_actions']]
    if len(gains) - len(losses) != new['events_served'] - old['events_served']:
        raise ValueError('고농도일 대응 변화와 날짜별 원장이 일치하는지 확인해 주세요.')
    return dict(method=method, label=comparison['methods'][method]['label'], amounts=amounts, old=old, new=new, rows=rows, gains=gains, losses=losses,
                actions=names, final_payment=comparison['final_payment'], fixed=comparison['lower'])


def financial_losses(trace):
    """Link each missed high day to a blocked action and the first earlier extra debit."""
    findings = []
    for loss in trace['losses']:
        for action in loss['old_actions']:
            if loss['after']['actions'][action] not in ('release', 'budget'):
                continue
            earlier = next((row for row in trace['rows'] if row['date'] < loss['date']
                            and row['after']['spent_krw'] > row['before']['spent_krw']), None)
            findings.append((loss, action, earlier))
            break
    return findings
