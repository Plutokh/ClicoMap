"""Find the least shared budget that meets a response target in the saved replay."""
from bisect import bisect_left
from collections import defaultdict
from functools import reduce

from .forecast_budget_frontier import Day, Offer, Outcome, plateaus
from .forecast_decision import RESPONSE_ACTIONS
from .forecast_funding_schedule import SHARED_ACCOUNT, immediate_releases, planned_accounts, validate_releases
from .forecast_replay_changes import scenario_key


def _offers(rows, costs):
    for row in rows:
        if 'actions' in row:
            selected = tuple(Offer(key, cost) for key, cost in costs.items()
                             if row['actions'].get(key) not in (None, 'rule', 'calendar'))
        else:
            selected = tuple(costs.values()) if row['triggered'] else ()
        yield Day(row['date'], row['observed_event'], selected)


def _budget_windows(profiles):
    starts = sorted({start for entries in profiles for start, _, _ in entries})
    ends = [[high for _, high, _ in entries] for entries in profiles]
    cap = profiles[0][-1][1]
    for start, stop in zip(starts, [*starts[1:], cap + 1], strict=True):
        results = [entries[bisect_left(highs, start)][2] for highs, entries in zip(ends, profiles, strict=True)]
        yield start, stop - 1, results


def _eligible_intervals(profiles, target, max_ordinary):
    ranges = []
    for start, end, results in _budget_windows(profiles):
        if min(row.events for row in results) < target or (max_ordinary is not None and max(row.ordinary for row in results) > max_ordinary):
            continue
        if ranges and ranges[-1][1] == start - 1:
            ranges[-1][1] = end
        else:
            ranges.append([start, end, results])
    return ranges


def _tradeoff(profiles, target, max_ordinary):
    """Find the best attainable bound when the other target stays fixed."""
    highest = lowest = None
    with_ordinary = with_high = None
    intervals = []
    for start, end, results in _budget_windows(profiles):
        high = min(row.events for row in results)
        ordinary = max(row.ordinary for row in results)
        highest = high if highest is None else max(highest, high)
        lowest = ordinary if lowest is None else min(lowest, ordinary)
        ordinary_ok = max_ordinary is None or ordinary <= max_ordinary
        if ordinary_ok and (with_ordinary is None or high > with_ordinary[0]):
            with_ordinary = (high, start)
        if high >= target and (with_high is None or ordinary < with_high[0]):
            with_high = (ordinary, start)
        if high >= target and ordinary_ok:
            if intervals and intervals[-1][1] + 1 == start:
                intervals[-1] = (intervals[-1][0], end)
            else:
                intervals.append((start, end))
    reasons = []
    if with_high is None:
        reasons.append('high_days')
    if with_ordinary is None:
        reasons.append('ordinary_days')
    if not reasons and with_ordinary[0] < target:
        reasons.append('day_tradeoff')
    return dict(reasons=reasons, highest=highest, lowest=lowest, with_ordinary=with_ordinary,
                with_high=with_high, intervals=intervals)


def review(replay, rule, target, max_ordinary=None, *, top_up_override=None, include_profiles=False,
           response_cohorts=None):
    """Keep dedicated funding, calendars and all earlier shared releases fixed."""
    request = replay['request']
    funding = request.get('funding')
    if (rule not in request['rules'] or type(target) is not int or not 0 <= target <= 999
            or max_ordinary is not None and (type(max_ordinary) is not int or not 0 <= max_ordinary <= 999)):
        raise ValueError('경보 기준과 목표 대응일을 확인해 주세요.')

    cap = request['budget_krw']
    costs = ({row['action']: row['daily_cost_krw'] for row in request['actions']} if 'actions' in request
             else {request['action']: request['daily_cost_krw']})
    scenarios = [row for row in replay['scenarios'] if row['rule'] == rule
                 and (not funding or row.get('plan_id') == 'joint_reserved')
                 and row.get('calendar_profile') != 'open' and row.get('release_profile') != 'upfront']
    selected = {scenario_key(row) for row in scenarios}
    if not selected or len(selected) != len(scenarios):
        raise ValueError('지정한 지급과 운영일을 사용한 시행안 기록을 확인해 주세요.')
    by_key = defaultdict(list)
    for row in replay['daily']:
        key = scenario_key(row)
        if key in selected:
            by_key[key].append(row)
    references = None
    if by_key.keys() != selected:
        raise ValueError('예산을 비교할 일별 기록이 빠졌습니다.')
    for rows in by_key.values():
        rows.sort(key=lambda row: row['date'])
        basis = [(row['date'], row['observed'], row['observed_event'], row['latest_observation_date']) for row in rows]
        if references is not None and basis != references:
            raise ValueError('예보와 시행안의 관측 기록이 같은 날짜를 사용해야 합니다.')
        references = basis

    start = references[0][0]
    accounts = planned_accounts(request)
    dated = request.get('releases')
    releases = validate_releases(dated, accounts) if dated else immediate_releases(start, accounts)
    shared = [(row['date'], row['amount_krw']) for row in releases if row['account'] == SHARED_ACCOUNT]
    reserved = [(row['date'], row['account'], row['amount_krw']) for row in releases if row['account'] != SHARED_ACCOUNT]
    reserve_total = sum(amount for _, _, amount in reserved)
    lower = reserve_total + sum(amount for _, amount in shared[:-1])
    confirmed_top_up = not funding or funding['top_up'] == 'shared'
    top_up = confirmed_top_up if top_up_override is None else top_up_override
    plans = defaultdict(dict)
    labels = {}
    methods = {}
    exclusive = request.get('allocation') == 'exclusive'
    for row in scenarios:
        model, _, plan = scenario_key(row)
        labels[plan] = row['plan'] if 'plan' in row else RESPONSE_ACTIONS[request['action']]
        methods[model] = row['label']
        days = list(_offers(by_key[model, rule, plan], costs))
        if len(days) != row['days'] or sum(day.event for day in days) != row['observed_events']:
            raise ValueError('일별 기록의 관측일과 요약이 일치하지 않습니다.')
        results = plateaus(days, lower, cap, shared or [(start, 0)], exclusive=exclusive,
                          reserved_releases=reserved, top_up=top_up, response_cohorts=response_cohorts,
                          per_alert_budget_krw=request.get('per_alert_budget_krw'))
        breakdown = tuple(sorted((item['account'], item['spent_krw']) for item in row['funding_accounts'])) if funding else ()
        cap_result = results[-1][2]
        saved = Outcome(row['events_served'], row['non_events_served'], row['spent_krw'], breakdown, cap_result.episodes)
        if top_up == confirmed_top_up and cap_result != saved:
            raise ValueError('현재 예산의 대응일과 집행액이 저장된 계산과 일치하지 않습니다.')
        plans[plan][model] = results

    rows = []
    for plan, profiles in plans.items():
        if profiles.keys() != methods.keys():
            raise ValueError('모든 시행안에 같은 예보 방법이 필요합니다.')
        ordered = [profiles[model] for model in methods]
        viable = _eligible_intervals(ordered, target, max_ordinary)
        lo, hi, exact = viable[0] if viable else (None, None, [])
        item = dict(plan_id=plan, plan=labels[plan], first_budget=lo, first_range_end=hi, intervals=[(a, b) for a, b, _ in viable],
            by_method=dict(zip(methods.values(), exact, strict=True)) if exact else {},
            by_method_at_cap={label: profiles[model][-1][2] for model, label in methods.items()},
            worst_events_at_cap=min(result[-1][2].events for result in ordered),
            worst_ordinary_at_cap=max(result[-1][2].ordinary for result in ordered))
        if include_profiles:
            item['profiles'] = {model: (methods[model], profiles[model]) for model in methods}
        rows.append(item)
    rows.sort(key=lambda row: (row['first_budget'] is None, row['first_budget'] or 0))
    final_payment = shared[-1][0] if dated and shared else None
    fixed_releases = [row for row in releases if row['account'] != SHARED_ACCOUNT or row['date'] != final_payment] if dated else []
    return dict(rows=rows, lower=lower, upper=cap, target=target, max_ordinary=max_ordinary, rule=rule, observed=sum(row[2] for row in references),
                methods=list(methods.values()), final_payment=final_payment, fixed_releases=fixed_releases,
                reserved={RESPONSE_ACTIONS[key]: amount for key, amount in funding['reserves_krw'].items()} if funding else {},
                reserve_total=reserve_total, top_up=top_up)


def compare_top_up(replay, rule, target, max_ordinary=None):
    """Compare the two funding rules on one observed calendar and budget domain."""
    if not replay['request'].get('funding'):
        raise ValueError('전용 재원이 지정된 시행안에서 공통 보충을 비교할 수 있습니다.')
    confirmed = review(replay, rule, target, max_ordinary)
    other = review(replay, rule, target, max_ordinary, top_up_override=not confirmed['top_up'])
    cases = [confirmed, other] if confirmed['top_up'] else [other, confirmed]
    return dict(cases=cases, confirmed=confirmed['top_up'])


def intersect_intervals(first, second):
    """Intersect two ordered lists of inclusive, disjoint won ranges."""
    a = b = 0
    shared = []
    while a < len(first) and b < len(second):
        left, right = first[a], second[b]
        start, end = max(left[0], right[0]), min(left[1], right[1])
        if start <= end:
            shared.append((start, end))
        a += left[1] <= right[1]
        b += right[1] <= left[1]
    return shared


def compare_rules(replay, rules, target, max_ordinary=None, *, keep_forecast_profiles=False):
    """Find minimum budgets separately and for one plan valid under either rule."""
    from .forecast_replay_rule_comparison import compare, matching_scenarios

    pairs = matching_scenarios(replay, rules)
    if not pairs:
        raise ValueError('같은 시행안에서 두 경보 기준의 결과를 먼저 계산해 주세요.')
    first, second = (review(replay, rule, target, max_ordinary, include_profiles=True) for rule in rules)
    left, right = ({row['plan_id']: row for row in case['rows']} for case in (first, second))
    if left.keys() != right.keys() or set(first['methods']) != set(second['methods']):
        raise ValueError('같은 시행안과 예보로 두 경보 기준을 비교해 주세요.')
    # Each budget review already matches dates across all plans and methods within
    # its rule. This paired ledger verifies the remaining cross-rule date alignment.
    pair = next((pair for pair in pairs if scenario_key(pair[0])[2] in left), None)
    if pair is None:
        raise ValueError('지정한 지급과 운영일을 사용한 경보 기준별 기록이 필요합니다.')
    compare(replay, pair)
    common = []
    for key, row in left.items():
        other = right[key]
        ranges = intersect_intervals(row['intervals'], other['intervals'])
        profiles = []
        details = []
        for rule, case in zip(rules, (row, other), strict=True):
            for model, (label, outcomes) in case.pop('profiles').items():
                profiles.append(outcomes)
                detail = dict(rule=rule, model=model, label=label, **_tradeoff([outcomes], target, max_ordinary))
                if keep_forecast_profiles:
                    detail['profile'] = outcomes
                details.append(detail)
        tradeoff = _tradeoff(profiles, target, max_ordinary)
        tradeoff['different_budgets'] = not ranges and all(not item['reasons'] for item in details)
        tradeoff['by_forecast'] = details
        common.append(dict(plan_id=key, plan=row['plan'], intervals=ranges,
                           first_budget=ranges[0][0] if ranges else None, tradeoff=tradeoff))
    common.sort(key=lambda row: (row['first_budget'] is None, row['first_budget'] or 0))
    return dict(cases=[first, second], common=common)


def compare_forecasts(replay, rule, target, max_ordinary=None, *, response_cohorts=None):
    """Build forecast-specific budget intervals for one saved alert rule."""
    case = review(replay, rule, target, max_ordinary, include_profiles=True, response_cohorts=response_cohorts)
    plans = []
    for row in case['rows']:
        forecasts = []
        for model, (label, outcomes) in row.pop('profiles').items():
            intervals = _eligible_intervals([outcomes], target, max_ordinary)
            forecasts.append(dict(rule=rule, model=model, label=label, profile=outcomes,
                                  intervals=[(start, end) for start, end, _ in intervals]))
        plans.append(dict(plan_id=row['plan_id'], plan=row['plan'], intervals=row['intervals'],
                          tradeoff={'by_forecast': forecasts}))
    return dict(cases=[case], common=plans)


def _forecast_bounds(plan):
    bounds = defaultdict(list)
    labels = {}
    for case in plan['tradeoff']['by_forecast']:
        model = case['model']
        bounds[model].append(case['intervals'])
        labels[model] = case['label']
    return {model: reduce(intersect_intervals, cells) for model, cells in bounds.items()}, labels


def forecast_scope_rows(plan):
    """Use both rules for each kept forecast and retain the same plan and budgets."""
    both, labels = _forecast_bounds(plan)
    if len(both) < 2:
        return []
    rows = [dict(omitted=None, label=None, kept=list(labels.values()), intervals=plan['intervals'])]
    for model, label in labels.items():
        remaining = [key for key in labels if key != model]
        intervals = reduce(intersect_intervals, (both[key] for key in remaining))
        rows.append(dict(omitted=model, label=label, kept=[labels[key] for key in remaining], intervals=intervals))
    return rows


def forecast_set_rows(plan, groups):
    """Intersect all selected alert rules for two explicit, distinct forecast sets."""
    both, labels = _forecast_bounds(plan)
    if len(groups) != 2 or any(not group for group in groups):
        raise ValueError('A와 B에 비교할 예보를 각각 하나 이상 알려주세요.')
    if set(groups[0]) == set(groups[1]):
        raise ValueError('A와 B에 같은 예보가 들어 있습니다. 서로 다른 구성을 알려주세요.')
    if any(model not in both for group in groups for model in group):
        available = ', '.join(labels.values())
        raise ValueError(f'현재 계산에 포함된 예보는 {available}입니다. 이 중에서 두 조합을 골라 주세요.')
    return [
        dict(group=name, models=group, label=None, kept=[labels[model] for model in group],
             intervals=reduce(intersect_intervals, (both[model] for model in group)))
        for name, group in zip(('A', 'B'), groups, strict=True)
    ]


def forecast_sets_at_budget(comparison, plan, groups, request):
    """Use the exact budget plateau for each forecast and rule without changing the plan."""
    cases = forecast_set_rows(plan, groups)
    base = comparison['cases'][0]
    if request.get('invalid'):
        raise ValueError('비교할 예산을 0원 이상의 정수 금액으로 알려주세요.')
    reference = request.get('reference')
    if reference in ('A', 'B'):
        chosen = cases[1 if reference == 'B' else 0]
        if not chosen['intervals']:
            raise ValueError(f'{reference} 조합의 최소 예산이 현재 검토 범위에는 없습니다. 같은 예산을 직접 알려주세요.')
        budget = chosen['intervals'][0][0]
    else:
        budget = base['upper'] if reference == 'cap' else request.get('amount')
    if type(budget) is not int or not base['lower'] <= budget <= base['upper']:
        raise ValueError(f'현재 지급 조건에서 비교할 수 있는 예산은 {base["lower"]:,}원부터 {base["upper"]:,}원까지입니다.')
    checks = {}
    for cell in plan['tradeoff']['by_forecast']:
        outcome = next((value for a, b, value in cell['profile'] if a <= budget <= b), None)
        if outcome is None:
            raise ValueError('선택한 예산을 포함하는 예보별 집행 기록이 없습니다.')
        failures = []
        if outcome.events < base['target']:
            failures.append('고농도 대응 부족')
        if base['max_ordinary'] is not None and outcome.ordinary > base['max_ordinary']:
            failures.append('평상시 대응 초과')
        checks.setdefault(cell['model'], []).append(dict(rule=cell['rule'], label=cell['label'], events=outcome.events,
                                                        ordinary=outcome.ordinary, spent=outcome.spent, failures=failures))
    rows = []
    for case in cases:
        records = [item for model in case['models'] for item in checks[model]]
        rows.append(dict(group=case['group'], events=min(row['events'] for row in records),
                         ordinary=max(row['ordinary'] for row in records),
                         feasible=all(not row['failures'] for row in records), records=records))
    return budget, rows


def forecast_budget_plan(comparison, selected_id=None):
    """Keep an explicitly selected implementation plan as budget goals change."""
    plans = comparison['common']
    if selected_id is None:
        return plans[0]
    selected = next((plan for plan in plans if plan['plan_id'] == selected_id), None)
    if selected is None:
        raise ValueError('선택한 시행안의 예보 비교 기록이 없습니다. 시행안을 다시 골라 주세요.')
    return selected


def forecast_budget_limits(group, target, max_ordinary):
    """Return the rows driving the least high-day and most ordinary-day response."""
    records = group['records']
    low = min(records, key=lambda row: row['events'])
    high = max(records, key=lambda row: row['ordinary'])
    limiting = []
    if group['feasible'] or low['events'] < target:
        limiting.append(low)
    if max_ordinary is not None and (group['feasible'] or high['ordinary'] > max_ordinary) and high not in limiting:
        limiting.append(high)
    return limiting


def forecast_scope_example(comparison, omitted=None):
    """Select a matching plan, favoring where changing only forecasts matters."""
    candidates = []
    for plan in comparison['common']:
        for row in forecast_scope_rows(plan)[1:]:
            if omitted is not None and row['omitted'] != omitted:
                continue
            intervals = row['intervals']
            if intervals:
                changed = intervals != plan['intervals']
                candidates.append((not changed, intervals[0][0], plan, row))
    if not candidates:
        return None, None
    _, _, plan, row = min(candidates, key=lambda item: item[:2])
    return plan, row


def tradeoff_option(comparison, keep):
    """Choose the best achievable other target, breaking ties by least budget."""
    field = 'with_high' if keep == 'high' else 'with_ordinary'
    rows = [row for row in comparison['common'] if row['tradeoff'][field] is not None]
    def rank(row):
        days, budget = row['tradeoff'][field]
        return (days if keep == 'high' else -days), budget
    best = min(rows, key=rank, default=None)
    return (best, best['tradeoff'][field]) if best is not None else (None, None)
