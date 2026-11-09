"""Explain reversals in high-day response using the signed daily replay."""
from itertools import combinations

from .forecast_replay_changes import scenario_key


def reversals(review):
    """Return plan and method pairs that strictly reverse the response-day ranking."""
    pairs = []
    for first, second in combinations(review['records'], 2):
        margin = {method: second['method_served'][method] - first['method_served'][method]
                  for method in review['methods']}
        for method_a, method_b in combinations(margin, 2):
            if margin[method_a] * margin[method_b] < 0:
                pairs.append(((first['id'], second['id']), (method_a, method_b)))
    return pairs


def trace(replay, rule, plans, methods):
    """Reconcile each method's B-minus-A response margin to the same dates."""
    if len(plans) != 2 or len(methods) != 2 or len(set(plans)) != 2 or len(set(methods)) != 2:
        raise ValueError('서로 다른 시행안과 예보를 각각 두 가지 골라주세요.')
    keys = [(method, rule, plan) for method in methods for plan in plans]
    records = {key: {} for key in keys}
    scenarios = {}
    for row in replay['scenarios']:
        key = scenario_key(row)
        if key in records:
            if key in scenarios:
                raise ValueError('시행안과 예보가 중복됐습니다.')
            scenarios[key] = row
    if scenarios.keys() != records.keys():
        raise ValueError('두 시행안에 모두 연결된 예보를 골라주세요.')
    for row in replay['daily']:
        key = scenario_key(row)
        if key in records:
            rows = records[key]
            if row['date'] in rows:
                raise ValueError('일별 기록에 날짜가 중복됐습니다.')
            rows[row['date']] = row

    days = records[keys[0]].keys()
    counts = dict.fromkeys(keys, 0)
    spending = dict.fromkeys(keys, 0)
    observed = 0
    changes = []
    if not days or any(rows.keys() != days or len(rows) != scenarios[key]['days']
                       for key, rows in records.items()):
        raise ValueError('네 계산에서 비교할 날짜가 일치하지 않습니다.')
    for date in sorted(days):
        entries = [records[key][date] for key in keys]
        actual, event, latest = (entries[0][field] for field in ('observed', 'observed_event', 'latest_observation_date'))
        if (any((row['observed'], row['observed_event'], row['latest_observation_date']) != (actual, event, latest)
                for row in entries)
                or any(entries[i]['forecast'] != entries[i + 1]['forecast'] for i in (0, 2))):
            raise ValueError('네 계산의 관측 또는 같은 예보의 기록이 일치하지 않습니다.')
        for key, row in zip(keys, entries, strict=True):
            spending[key] += row['spent_krw']
            counts[key] += int(event and row['responded'])
        if not event:
            continue
        observed += 1
        margins = tuple(int(entries[i + 1]['responded']) - int(entries[i]['responded']) for i in (0, 2))
        if margins[0] != margins[1]:
            changes.append(dict(date=date, observed=actual, margins=margins, entries=entries))

    for key in keys:
        scenario = scenarios[key]
        if (observed, counts[key], spending[key]) != (scenario['observed_events'], scenario['events_served'], scenario['spent_krw']):
            raise ValueError('일별 기록의 관측일·대응일·집행액이 요약과 일치하지 않습니다.')
    margins = tuple(counts[keys[i + 1]] - counts[keys[i]] for i in (0, 2))
    if sum(b - a for a, b in (row['margins'] for row in changes)) != margins[1] - margins[0]:
        raise ValueError('날짜별 순위 차이와 기간 전체의 차이가 일치하지 않습니다.')
    return dict(days=len(days), observed=observed, margins=margins, changes=changes,
                scenarios=[scenarios[key] for key in keys])
