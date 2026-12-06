"""Compare two alert statistics for exactly the same archived operations."""
from collections import defaultdict

from .forecast_decision import RESPONSE_RULES
from .forecast_replay_changes import scenario_key


def matching_scenarios(replay, rules):
    """Match by forecast and plan, keeping the requested direction of comparison."""
    if len(rules) != 2 or len(set(rules)) != 2 or not set(rules) <= RESPONSE_RULES.keys():
        raise ValueError('서로 다른 경보 기준 두 가지를 선택해 주세요.')
    if not set(rules) <= set(replay['request']['rules']):
        return []
    by_plan = defaultdict(dict)
    for row in replay['scenarios']:
        model, rule, plan = scenario_key(row)
        if rule in rules:
            pair = by_plan[model, plan]
            if rule in pair:
                raise ValueError('같은 예보·시행안·경보의 결과가 중복됐습니다.')
            pair[rule] = row
    matched = []
    for pair in by_plan.values():
        if pair.keys() != set(rules):
            raise ValueError('같은 시행안과 예보에서 두 경보 기준의 결과가 필요합니다.')
        first, second = (pair[rule] for rule in rules)
        if any(first.get(key) != second.get(key) for key in ('release_profile', 'calendar_profile', 'days', 'observed_events')):
            raise ValueError('두 경보 기준의 지급·운영일과 관측 범위가 일치하지 않습니다.')
        matched.append((first, second))
    return matched


def _summary(rows):
    return (sum(row['responded'] and row['observed_event'] for row in rows),
            sum(row['responded'] and not row['observed_event'] for row in rows),
            sum(row['spent_krw'] for row in rows))


def _day(row):
    return dict(value=row['forecast'], responded=row['responded'], reason=row['reason'],
                actions=tuple(action for action, status in row.get('actions', {}).items() if status == 'responded'),
                before=row['remaining_krw'] + row['spent_krw'], spent=row['spent_krw'])


def compare(replay, pair):
    """Reconcile the paired daily rows with both archived period totals."""
    first, second = pair
    keys = tuple(scenario_key(row) for row in pair)
    if first['model'] != second['model'] or first.get('plan_id') != second.get('plan_id') or first['rule'] == second['rule']:
        raise ValueError('같은 시행안과 예보를 두 경보 기준에서 비교해 주세요.')
    ledgers = {key: {} for key in keys}
    for row in replay['daily']:
        key = scenario_key(row)
        if key not in ledgers:
            continue
        if row['date'] in ledgers[key]:
            raise ValueError('일별 경보 결과에 날짜가 중복됐습니다.')
        ledgers[key][row['date']] = row
    a, b = ledgers.values()
    if not a or a.keys() != b.keys() or len(a) != first['days'] or len(b) != second['days']:
        raise ValueError('두 경보 기준에서 같은 날짜의 결과가 필요합니다.')
    for rows, scenario in zip((a, b), pair, strict=True):
        if (sum(row['observed_event'] for row in rows.values()) != scenario['observed_events']
                or _summary(rows.values()) != (scenario['events_served'], scenario['non_events_served'], scenario['spent_krw'])):
            raise ValueError('일별 대응·집행액과 기간 합계가 일치하지 않습니다.')
    changed = []
    for date in sorted(a):
        row, other = a[date], b[date]
        if any(row[key] != other[key] for key in ('observed', 'observed_event', 'latest_observation_date')):
            raise ValueError('같은 날짜의 관측 농도와 사용한 자료 시점이 일치하지 않습니다.')
        before, after = _day(row), _day(other)
        fields = ('responded', 'actions', 'spent')
        if any(before[key] != after[key] for key in fields):
            changed.append(dict(date=date, observed=row['observed'], event=row['observed_event'], before=before, after=after))
    gained = sum(row['event'] and not row['before']['responded'] and row['after']['responded'] for row in changed)
    losses = [row for row in changed if row['event'] and row['before']['responded'] and not row['after']['responded']]
    if gained - len(losses) != second['events_served'] - first['events_served']:
        raise ValueError('일별 대응과 경보 기준별 기간 집계가 일치하지 않습니다.')
    return dict(changes=changed, gained=gained, lost=len(losses),
                cash_missed=sum(row['after']['reason'] in ('budget', 'release') for row in losses))
