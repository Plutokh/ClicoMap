"""Score matched operations under an explicit missed-day trade-off."""
from collections import defaultdict
from fractions import Fraction
from itertools import combinations
from math import isfinite

from .forecast_replay_changes import scenario_key


MAX_WEIGHT = 1000
INSUFFICIENT = '같은 시행안에서 예보 또는 경보 기준을 두 가지 이상 계산한 뒤 비교할 수 있습니다.'


def _checked_rows(replay):
    scenarios = {}
    for row in replay['scenarios']:
        key = scenario_key(row)
        if key in scenarios:
            raise ValueError('같은 예보·경보·시행안의 결과가 중복됐습니다.')
        scenarios[key] = row
    ledgers = defaultdict(dict)
    for row in replay['daily']:
        key, day = scenario_key(row), row['date']
        if key not in scenarios or day in ledgers[key]:
            raise ValueError('같은 시행안의 일별 대응 기록을 확인해 주세요.')
        ledgers[key][day] = row
    return scenarios, ledgers


def highest_missed(readings):
    readings = sorted(readings)
    if not readings:
        return None
    if any(not isfinite(value) for _, value in readings):
        raise ValueError('미대응일의 관측 농도를 확인해 주세요.')
    peak = max(value for _, value in readings)
    dates = [day for day, value in readings if value == peak]
    return dict(observed=peak, date=dates[0], days=len(dates))


def _scored(row, ledger, budget, weight):
    events = sum(item['observed_event'] for item in ledger.values())
    high = sum(item['observed_event'] and item['responded'] for item in ledger.values())
    ordinary = sum(not item['observed_event'] and item['responded'] for item in ledger.values())
    spent = sum(item['spent_krw'] for item in ledger.values())
    if ((len(ledger), events, high, ordinary, spent) != tuple(row[field] for field in
            ('days', 'observed_events', 'events_served', 'non_events_served', 'spent_krw')) or not 0 <= spent <= budget):
        raise ValueError('일별 대응 기록과 기간 합계 또는 예산이 일치하지 않습니다.')
    missed = events - high
    peak = highest_missed((day, item['observed']) for day, item in ledger.items()
                          if item['observed_event'] and not item['responded'])
    return dict(model=row['model'], label=row['label'], rule=row['rule'], missed=missed, ordinary=ordinary,
                score=missed * weight + ordinary if weight is not None else None, spent_krw=spent, peak=peak)


def _crossings(rows):
    vectors = {(row['missed'], row['ordinary']) for row in rows}
    points = {Fraction(b[1] - a[1], a[0] - b[0]) for a, b in combinations(vectors, 2) if a[0] != b[0]}
    for point in sorted(value for value in points if 0 < value < MAX_WEIGHT):
        lowest = min(row['missed'] * point + row['ordinary'] for row in rows)
        tied = [row for row in rows if row['missed'] * point + row['ordinary'] == lowest]
        if len({row['missed'] for row in tied}) > 1:
            yield dict(weight=point, leaders=tied)


def review(replay, weight, *, rules=None):
    """Keep separate plans, payment profiles and calendars out of each other's ranking."""
    if weight is not None and (not isinstance(weight, Fraction) or not 0 <= weight <= MAX_WEIGHT):
        raise ValueError(f'고농도일 미대응 부담을 0~{MAX_WEIGHT:,}배 사이로 알려주세요.')
    scenarios, ledgers = _checked_rows(replay)
    groups = defaultdict(list)
    for key, row in scenarios.items():
        if not rules or row['rule'] in rules:
            groups[key[2], row.get('release_profile'), row.get('calendar_profile')].append((key, row))
    budget = replay['request']['budget_krw']
    result = []
    for items in groups.values():
        if len(items) < 2:
            continue
        first = items[0][1]
        rows, reference = [], None
        for key, row in items:
            ledger = ledgers[key]
            identity = {day: (item['observed'], item['observed_event'], item['latest_observation_date'])
                        for day, item in ledger.items()}
            if not identity or reference is not None and identity != reference:
                raise ValueError('같은 날짜의 관측 농도와 예보에 쓴 관측 시점이 일치해야 비교할 수 있습니다.')
            reference = identity
            rows.append(_scored(row, ledger, budget, weight))
        # Monetary spending is shown separately and never breaks a burden-score tie.
        rows.sort(key=lambda row: (row['score'] if weight is not None else 0, row['label'], row['rule']))
        leaders = [row for row in rows if weight is not None and row['score'] == rows[0]['score']]
        result.append(dict(plan=first.get('plan', '지정 조치'), plan_id=first.get('plan_id'),
                           release=first.get('release_profile'),
                           calendar=first.get('calendar_profile'), days=first['days'], high=first['observed_events'],
                           rows=rows, leaders=leaders, crossings=list(_crossings(rows)) if weight is not None else []))
    if not result:
        raise ValueError(INSUFFICIENT)
    result.sort(key=lambda row: (row['release'] == 'upfront', row['calendar'] == 'open'))
    return dict(weight=weight, budget=budget, groups=result)
