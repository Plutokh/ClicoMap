"""Build a review of a saved monthly plan from the same cohort matrices."""

import numpy as np

from clicomap.planning import policy_pathways as planning


def monthly_audit(doc, matrix, quantities, species_index, case_index, labels):
    request = doc['request']
    monthly = doc['monthly']
    cases = matrix['cases']
    by_case = matrix['effects'][:, species_index] @ quantities + matrix['fixedeffect'][:, species_index]
    cumulative = by_case.cumsum(axis=1)
    spend = matrix['costs'] @ quantities + matrix['fixedcost']
    operating = matrix['op'] @ quantities + matrix['fixedop']
    budget = [row['budget_krw'] for row in monthly]
    cash, expired = _cash_path(request, budget, spend)
    goal = request['goal']
    rows = [
        dict(month=row['month'], budget=budget[t], spend=float(spend[t]), cash=cash[t],
             expired=expired[t], install=float(spend[t] - operating[t]), operate=float(operating[t]),
             lower=float(cumulative[:, t].min()), upper=float(cumulative[:, t].max()))
        for t, row in enumerate(monthly)
    ]
    saved_case_totals = [doc['scenario_totals'][case][goal] for case in cases]
    cost_error = max(abs(a - b['spend_krw']) for a, b in zip(spend, monthly, strict=True))
    cash_error = max(abs(a - b['cash_krw']) for a, b in zip(cash, monthly, strict=True))
    expiry_error = max(abs(a - b['expired_krw']) for a, b in zip(expired, monthly, strict=True))
    cumulative_error = max(abs(a['lower'] - b['cumulative_low_kg'][goal]) for a, b in zip(rows, monthly, strict=True))
    if (max(cost_error, cash_error, expiry_error) > .01 or cumulative_error > 1e-6
            or not np.allclose(cumulative[:, -1], saved_case_totals, atol=1e-6, rtol=0)
            or min(cash) < -.01):
        raise ValueError('월별 효과·비용·잔액이 저장된 계산과 다릅니다.')

    return dict(rows=rows, scenarios=[dict(label=labels.get(name, name), kg=value)
                           for name, value in zip(cases, saved_case_totals, strict=True)],
                example=_cohort_example(request, matrix, quantities, species_index, case_index),
                min_cash=min(cash))


def _cash_path(request, budget, spend):
    cash, expired = 0., 0.
    balances, expiries = [], []
    for t, (received, paid) in enumerate(zip(budget, spend, strict=True)):
        if t and not request['carryover'] and t % request['budget_period_months'] == 0:
            expired += max(0., cash)
            cash = 0.
        cash += received - float(paid)
        balances.append(cash)
        expiries.append(expired)
    return balances, expiries


def _cohort_example(request, matrix, quantities, species_index, case_index):
    n = matrix['n']
    case = matrix['cases'][case_index]
    goal = request['goal']
    for j in np.flatnonzero(quantities):
        effect = matrix['effects'][case_index, species_index, :, j]
        active = np.flatnonzero(np.abs(effect) > 1e-8)
        if not len(active):
            continue
        month_index = int(active[0])
        index, order_index = divmod(int(j), n)
        policy = request['policies'][index]
        month = matrix['clock'][month_index]
        annual = policy['effects_annual_kg'][case][goal]
        weight = policy['seasonal_weights'][int(month[-2:]) - 1]
        explicit = 'monthly_effects_kg' in policy
        base = policy['monthly_effects_kg'][case][goal][month_index] if explicit else annual * weight
        return dict(policy=policy['name'], quantity=int(quantities[j]), order=matrix['clock'][order_index],
                    month=month, lead=policy['lead_months'], lag=policy['lag_months'],
                    base=float(base), factor=float(effect[month_index]/base),
                    annual=annual, weight=weight, explicit=explicit,
                    contribution=float(effect[month_index] * quantities[j]))
    return None


def comparable_budget(doc, history):
    """Only compare a past plan when every input except the budget matches."""
    request = doc['request']
    stable = {key: value for key, value in request.items() if key != 'budget_krw'}
    if request['rules'] or request['frozen_months']:
        return None
    for record in reversed(history):
        result = record.get('result') or {}
        if result.get('kind') != 'pathway':
            continue
        earlier = result['document']
        old = earlier['request']
        if (earlier.get('status') != 'conditional_plan'
                or old.get('budget_krw') == request['budget_krw']
                or {key: value for key, value in old.items() if key != 'budget_krw'} != stable):
            continue
        try:
            planning.validate(earlier)
        except (ValueError, KeyError, TypeError):
            continue
        goal = request['goal']
        rows = earlier['monthly']
        old_balances, _ = _cash_path(request, request['budget_krw'], [row['spend_krw'] for row in rows])
        return dict(budget=sum(old['budget_krw']), prior_kg=earlier['totals'][goal]['low_kg'],
                    old_balances=old_balances, gap=max(0., -min(old_balances)))
    return None
