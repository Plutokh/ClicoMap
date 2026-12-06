"""Find exact budget intervals for one set of announcement candidates."""
from dataclasses import replace
from datetime import date, timedelta

from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT

from .forecast_vote_budget import budget_domain


MAX_REPLAYS = 4_096


def extend_request(request, current, ceiling):
    if type(ceiling) is not int or not current <= ceiling <= 10**14:
        raise ValueError(f'검토할 총예산 상한을 현재 {current:,}원 이상으로 알려주세요.')
    _, saved_cap, final = budget_domain(request)
    if ceiling <= saved_cap:
        return request
    revised = dict(request, budget_krw=ceiling)
    if 'releases' not in request:
        return revised
    if final is None:
        raise ValueError('기존 일정에 공통 재원 지급이 없습니다. 증액분의 공통 재원 지급일을 먼저 지정해 주세요.')
    revised['releases'] = [dict(row, amount_krw=row['amount_krw'] + ceiling - saved_cap)
                           if (row['account'], row['date']) == (SHARED_ACCOUNT, final) else dict(row)
                           for row in request['releases']]
    return revised


def _eligible_high(services, notices):
    return len({item.day for item in services if item.high and item.alarm and item.operating and not item.cancel
                and not any(notice.covers(item.day, item.action) for notice in notices)})


def _booking_dates(services, terms, notices):
    for item in services:
        if not item.alarm or not item.operating:
            continue
        coverage = tuple(index for index, notice in enumerate(notices) if notice.covers(item.day, item.action))
        if coverage:
            booking = date.fromisoformat(item.day) - timedelta(days=terms[item.action].lead_days)
            yield booking.isoformat(), coverage


def _finish(cases, lower, upper, payment_day):
    possible = [row for row in cases if row['intervals']]
    return dict(lower=lower, upper=upper, payment_day=payment_day, cases=cases, feasible=len(possible),
                minimum=min((row['intervals'][0][0] for row in possible), default=None))


def assess(search, services, terms, lower, upper, payment_day, profile):
    settings = search['settings']
    if settings.min_high is None and settings.max_ordinary is None:
        raise ValueError('예산을 비교할 고농도 최소 대응일이나 평상시 대응 상한을 먼저 알려주세요.')
    notices = search['notices']
    bound = _eligible_high(services, notices)
    target = settings.min_high if settings.min_high is not None else 0
    booking_dates = tuple(_booking_dates(services, terms, notices))
    equivalent = {}
    cases = []
    for index, row in enumerate(search['rows'], 1):
        dates = row['dates']
        evidence = dict(intervals=(), maximum_high=None, minimum_ordinary=None)
        if bound >= target:
            # Notices before or on the booking date all prevent that booking.
            # A later notice can change held cash or the refund date.
            effect = tuple(max(booking, min(dates[i] for i in covered)) for booking, covered in booking_dates)
            if effect not in equivalent:
                scenario = tuple(replace(item, announced=day) for item, day in zip(notices, dates, strict=True))
                equivalent[effect] = profile(scenario, target, settings.max_ordinary)
            evidence = equivalent[effect]
        cases.append(dict(dates=dates, index=index, eligible_high=bound, structural=bound < target, **evidence))
    return _finish(cases, lower, upper, payment_day)


def intersect(first, second):
    """Intersect two sorted lists of disjoint inclusive intervals."""
    result = []
    left = right = 0
    while left < len(first) and right < len(second):
        a, b = first[left], second[right]
        lower, upper = max(a[0], b[0]), min(a[1], b[1])
        if lower <= upper:
            result.append((lower, upper))
        left += a[1] <= b[1]
        right += b[1] <= a[1]
    return tuple(result)


def across_models(reports, ordered_cases):
    initial = next(iter(reports.values()))
    dimensions = 'lower', 'upper', 'payment_day'
    if any(any(report[key] != initial[key] for key in dimensions) for report in reports.values()):
        raise ValueError('같은 예산 범위와 추가 지급일에서 예보별 후보를 비교해 주세요.')
    indexed = {model: {row['dates']: row for row in report['cases']} for model, report in reports.items()}
    cases = []
    for index, row in enumerate(ordered_cases, 1):
        dates = row['dates']
        breakdown = {model: records[dates] for model, records in indexed.items()}
        intervals = ((initial['lower'], initial['upper']),)
        for record in breakdown.values():
            intervals = intersect(intervals, record['intervals'])
        cases.append(dict(dates=dates, index=index, intervals=intervals, by_model=breakdown,
                          eligible_high=min(record['eligible_high'] for record in breakdown.values()),
                          structural=any(record['structural'] for record in breakdown.values()),
                          maximum_high=None, minimum_ordinary=None))
    return dict(_finish(cases, *(initial[key] for key in dimensions)), models=tuple(reports))
