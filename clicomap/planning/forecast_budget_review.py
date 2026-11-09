"""Find the least shared budget that meets a response target in the saved replay."""
from bisect import bisect_left
from collections import defaultdict

from .forecast_budget_frontier import Day, Outcome, plateaus
from .forecast_decision import RESPONSE_ACTIONS
from .forecast_replay_changes import scenario_key


def _offers(rows, costs):
    for row in rows:
        if 'actions' in row:
            selected = tuple(cost for key, cost in costs.items()
                             if row['actions'].get(key) not in (None, 'rule', 'calendar'))
        else:
            selected = tuple(costs.values()) if row['triggered'] else ()
        yield Day(row['date'], row['observed_event'], selected)


def _eligible_intervals(profiles, target, max_ordinary):
    starts = sorted({start for entries in profiles for start, _, _ in entries})
    ends = [[high for _, high, _ in entries] for entries in profiles]
    cap = profiles[0][-1][1]
    ranges = []
    for start, stop in zip(starts, [*starts[1:], cap + 1], strict=True):
        results = [entries[bisect_left(highs, start)][2] for highs, entries in zip(ends, profiles, strict=True)]
        if min(row.events for row in results) < target or (max_ordinary is not None and max(row.ordinary for row in results) > max_ordinary):
            continue
        if ranges and ranges[-1][1] == start - 1:
            ranges[-1][1] = stop - 1
        else:
            ranges.append([start, stop - 1, results])
    return ranges


def review(replay, rule, target, max_ordinary=None):
    """Keep releases before the last one fixed, and never widen calendars or actions."""
    request = replay['request']
    if 'funding' in request:
        raise ValueError('전용 재원이 있는 시행안은 예산별 공통·전용 배분을 정해야 합니다. 현재 비교는 공통 재원에서 계산합니다.')
    if (rule not in request['rules'] or type(target) is not int or not 0 <= target <= 999
            or max_ordinary is not None and (type(max_ordinary) is not int or not 0 <= max_ordinary <= 999)):
        raise ValueError('경보 기준과 목표 대응일을 확인해 주세요.')

    cap = request['budget_krw']
    costs = ({row['action']: row['daily_cost_krw'] for row in request['actions']} if 'actions' in request
             else {request['action']: request['daily_cost_krw']})
    scenarios = [row for row in replay['scenarios'] if row['rule'] == rule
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

    payments = [(row['date'], row['amount_krw']) for row in request.get('releases', [])] or [(references[0][0], cap)]
    if sum(amount for _, amount in payments) != cap:
        raise ValueError('지급 합계와 예산 상한이 일치해야 합니다.')
    lower = sum(amount for _, amount in payments[:-1])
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
        results = plateaus(days, lower, cap, payments, exclusive=exclusive)
        if results[-1][2] != Outcome(row['events_served'], row['non_events_served'], row['spent_krw']):
            raise ValueError('현재 예산의 대응일과 집행액이 저장된 계산과 일치하지 않습니다.')
        plans[plan][model] = results

    rows = []
    for plan, profiles in plans.items():
        if profiles.keys() != methods.keys():
            raise ValueError('모든 시행안에 같은 예보 방법이 필요합니다.')
        ordered = [profiles[model] for model in methods]
        viable = _eligible_intervals(ordered, target, max_ordinary)
        lo, hi, exact = viable[0] if viable else (None, None, [])
        rows.append(dict(plan=labels[plan], first_budget=lo, first_range_end=hi, intervals=[(a, b) for a, b, _ in viable],
            by_method=dict(zip(methods.values(), exact, strict=True)) if exact else {},
            worst_events_at_cap=min(result[-1][2].events for result in ordered),
            worst_ordinary_at_cap=max(result[-1][2].ordinary for result in ordered)))
    rows.sort(key=lambda row: (row['first_budget'] is None, row['first_budget'] or 0))
    return dict(rows=rows, lower=lower, upper=cap, target=target, max_ordinary=max_ordinary, rule=rule, observed=sum(row[2] for row in references),
                methods=list(methods.values()), final_payment=payments[-1][0] if request.get('releases') else None)
