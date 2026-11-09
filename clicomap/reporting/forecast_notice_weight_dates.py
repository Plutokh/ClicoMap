"""Compare compact action and payment evidence from two fixed-budget candidates."""

CASH = ('hold_krw', 'spent_krw', 'refund_krw', 'refund_credited_krw', 'cancelled_on', 'refund_credit_day')
FIELDS = ('status', *CASH)


def compact(ledger):
    return tuple((row['day'], row['action'], *(row.get(key) for key in FIELDS)) for row in ledger['rows']
                 if row['status'] == 'responded' or any(row.get(key) for key in CASH[:4]))


def _served(trace):
    return {(day, action) for day, action, status, *_ in trace if status == 'responded'}


def default_pair(report):
    eligible, leaders = report['eligible'], report['leaders']
    if len(leaders) < 2:
        return eligible[:2]
    first = leaders[0]
    cash_pair = None
    for candidate in leaders[1:]:
        for left, right in zip(first['forecasts'], candidate['forecasts'], strict=True):
            old, new = left.get('trace', ()), right.get('trace', ())
            if old == new:
                continue
            if _served(old) != _served(new):
                return [first, candidate]
            if cash_pair is None:
                cash_pair = [first, candidate]
    return cash_pair or leaders[:2]


def _checked(variant, observations, expected_high):
    if 'trace' not in variant or not observations:
        raise ValueError('날짜별 대응 기록을 불러오지 못했습니다.')
    entries = {(day, action): dict(zip(FIELDS, values, strict=True)) for day, action, *values in variant['trace']}
    if (len(entries) != len(variant['trace']) or any(day not in observations for day, _ in entries)
            or sum(item['spent_krw'] for item in entries.values()) != variant['spending']):
        raise ValueError('조치별 집행 기록과 기간 합계가 일치하지 않습니다.')
    responded = {day for (day, _), row in entries.items() if row['status'] == 'responded'}
    high = sum(observations[day][1] for day in responded)
    if (expected_high - high, len(responded) - high) != (variant['missed'], variant['ordinary']):
        raise ValueError('날짜별 대응과 기준일 집계가 일치하지 않습니다.')
    return entries, responded


def compare(report, first, second):
    if first == second:
        raise ValueError('서로 다른 공지일 조합을 골라 주세요.')
    known = {row['dates']: row for row in report['eligible']}
    if first not in known or second not in known:
        raise ValueError('같은 예산에서 기존 목표를 충족한 두 공지일 조합을 골라 주세요.')
    a, b = (known[dates]['forecasts'] for dates in (first, second))
    observations = report.get('observations') or {}
    results = []
    for left, right in zip(a, b, strict=True):
        if left['model'] != right['model']:
            raise ValueError('두 후보에 같은 예보를 사용해 주세요.')
        old, before = _checked(left, observations, report['high'])
        new, after = _checked(right, observations, report['high'])
        rows = []
        for day, action in sorted(old.keys() | new.keys()):
            earlier, later = old.get((day, action)), new.get((day, action))
            if earlier != later:
                observed, high = observations[day]
                action_changed = ((earlier or {}).get('status') == 'responded') != ((later or {}).get('status') == 'responded')
                rows.append(dict(day=day, action=action, observed=observed, high=high, action_changed=action_changed,
                                 before=earlier, after=later))
        gained, lost = after - before, before - after
        results.append(dict(model=left['model'], before=left['spending'], after=right['spending'],
                            gained_high=sum(observations[day][1] for day in gained),
                            lost_high=sum(observations[day][1] for day in lost),
                            gained_ordinary=sum(not observations[day][1] for day in gained),
                            lost_ordinary=sum(not observations[day][1] for day in lost), rows=rows))
    return results
