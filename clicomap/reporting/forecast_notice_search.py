"""Compare explicit announcement dates at one saved policy budget."""
from dataclasses import dataclass, replace
from itertools import product
from math import prod

from . import forecast_notice_funding_review as funding_review
from .forecast_notice_weight_dates import compact


MAX_CASES = 64
OBJECTIVES = {'fee': '취소 비용 최소', 'spend': '순집행액 최소', 'high': '고농도 대응 최대'}


@dataclass(frozen=True)
class Search:
    dates: tuple[tuple[str, ...], ...]
    objective: str | None = None
    min_high: int | None = None
    max_ordinary: int | None = None


def _summary(record):
    cancelled = [row for row in record['rows'] if row['status'] == 'notice_cancelled']
    return dict(high=record['high'], ordinary=record['ordinary'], spent_krw=record['spent_krw'],
                cancelled=len(cancelled), fee_krw=sum(row['spent_krw'] for row in cancelled))


def _objective(row, objective):
    return {'fee': row['fee_krw'], 'spend': row['spent_krw'], 'high': -row['high']}.get(objective, 0)


def _with_gaps(row, settings):
    high_gap = max(0, settings.min_high - row['high']) if settings.min_high is not None else 0
    ordinary_excess = max(0, row['ordinary'] - settings.max_ordinary) if settings.max_ordinary is not None else 0
    return dict(row, high_gap=high_gap, ordinary_excess=ordinary_excess, feasible=not (high_gap or ordinary_excess))


def _relaxations(rows, search):
    """Keep only changes for which neither target can be tightened on its own."""
    groups = {}
    for index, row in enumerate(rows):
        gap = row['high_gap'], row['ordinary_excess']
        groups.setdefault(gap, []).append(index)
    result = []
    for (high_gap, ordinary_excess), indices in sorted(groups.items()):
        if result and ordinary_excess >= result[-1]['ordinary_excess']:
            continue
        result.append(dict(high_gap=high_gap, ordinary_excess=ordinary_excess, first=indices[0], count=len(indices),
                           min_high=search.min_high - high_gap if search.min_high is not None else None,
                           max_ordinary=search.max_ordinary + ordinary_excess if search.max_ordinary is not None else None))
    return result


def diagnostic_case(review):
    if review['relaxations']:
        return review['relaxations'][0]['first']
    return next((index for index, row in enumerate(review['rows']) if not row['feasible']), 0)


def _rank(notices, search, baseline, rows):
    def order(row):
        preference = (_objective(row, search.objective), -row['high'], row['ordinary'], row['spent_krw'], row['fee_krw'])
        return (not row['feasible'], *(preference if search.objective else ()), row['dates'])

    rows.sort(key=order)
    feasible = sum(row['feasible'] for row in rows)
    tied = 0
    if feasible and search.objective:
        optimum = _objective(rows[0], search.objective)
        tied = sum(row['feasible'] and _objective(row, search.objective) == optimum for row in rows)
    return dict(notices=notices, baseline=baseline, rows=rows, feasible=feasible, tied=tied, settings=search,
                relaxations=[] if feasible else _relaxations(rows, search))


def compare(notices, search, current, replay, *, keep_trace=False):
    if len(notices) != len(search.dates) or not 1 <= prod(map(len, search.dates)) <= MAX_CASES:
        raise ValueError(f'공지 날짜 조합을 {MAX_CASES}개 이하로 지정해 주세요.')
    if search.objective is not None and search.objective not in OBJECTIVES:
        raise ValueError('취소 비용, 순집행액 또는 고농도 대응 중 비교 기준을 알려주세요.')
    baseline_dates = tuple(item.announced for item in notices)

    def outcome(record, dates):
        row = _with_gaps(dict(_summary(record), dates=dates), search)
        if keep_trace and row['feasible']:
            row['trace'] = compact(record)
        return row

    baseline = outcome(current, baseline_dates)
    rows = []
    for dates in product(*search.dates):
        if dates == baseline_dates:
            rows.append(baseline)
            continue
        scenario = tuple(replace(item, announced=day) for item, day in zip(notices, dates, strict=True))
        rows.append(outcome(replay(scenario), dates))
    return _rank(notices, search, baseline, rows)


def _envelope(by_model, search):
    rows = tuple(by_model.values())
    result = dict(dates=rows[0]['dates'], high=min(row['high'] for row in rows), ordinary=max(row['ordinary'] for row in rows),
                  spent_krw=max(row['spent_krw'] for row in rows), fee_krw=max(row['fee_krw'] for row in rows),
                  cancelled=max(row['cancelled'] for row in rows), by_model=by_model)
    return _with_gaps(result, search)


def across_models(searches, omitted):
    base = next(iter(searches.values()))
    if any((report['notices'], report['settings']) != (base['notices'], base['settings']) for report in searches.values()):
        raise ValueError('같은 중단 일정과 후보·대응 목표로 예보를 비교해 주세요.')
    indexed = {model: {row['dates']: row for row in report['rows']} for model, report in searches.items()}
    keys = next(iter(indexed.values())).keys()
    if any(rows.keys() != keys for rows in indexed.values()):
        raise ValueError('예보별로 비교할 공지일 조합을 동일하게 지정해 주세요.')
    search = base['settings']
    baseline = _envelope({model: report['baseline'] for model, report in searches.items()}, search)
    rows = [_envelope({model: outcomes[dates] for model, outcomes in indexed.items()}, search) for dates in keys]
    counts = {model: report['feasible'] for model, report in searches.items()}
    result = dict(_rank(base['notices'], search, baseline, rows), models=tuple(searches), omitted=omitted,
                  feasible_by_model=counts)
    if 'budget_review' in base:
        result['budget_review'] = funding_review.across_models(
            {model: report['budget_review'] for model, report in searches.items()}, result['rows'])
    return result
