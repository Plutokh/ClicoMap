"""Exact response plateaus as the shared budget or final installment changes."""
from dataclasses import dataclass


MAX_PLATEAUS = 2_048


@dataclass(frozen=True)
class Day:
    date: str
    event: bool
    offers: tuple[int, ...]


@dataclass(frozen=True)
class Outcome:
    events: int
    ordinary: int
    spent: int


def _cash_path(days, budget, installments, exclusive):
    """Return the result and the first additional budget that can change a decision."""
    final_date = installments[-1][0]
    fixed = dict(installments[:-1])
    released = spent = events = ordinary = 0
    next_break = None
    for day in days:
        flexible = day.date >= final_date
        released = budget if flexible else released + fixed.get(day.date, 0)
        responded = False
        for cost in day.offers:
            needed = spent + cost
            if needed <= released:
                spent = needed
                responded = True
                if exclusive:
                    break
            elif flexible and (next_break is None or needed < next_break):
                next_break = needed
        if responded:
            events += day.event
            ordinary += not day.event
    return Outcome(events, ordinary, spent), next_break


def plateaus(days, lower, upper, installments, *, exclusive=False):
    """Follow every affordability breakpoint, preserving gaps and nonmonotone response."""
    if not days or any(a.date >= b.date for a, b in zip(days, days[1:])):
        raise ValueError('예산을 비교할 일별 기록은 날짜순이며 중복이 없어야 합니다.')
    if (not installments or any(a[0] >= b[0] for a, b in zip(installments, installments[1:]))
            or not {date for date, _ in installments} <= {day.date for day in days}
            or any(type(value) is not int or value < 0 for _, value in installments)):
        raise ValueError('고정 지급과 마지막 지급 날짜·금액을 확인해 주세요.')
    fixed = sum(amount for _, amount in installments[:-1])
    if (type(lower) is not int or type(upper) is not int or not fixed <= lower <= upper <= 10**14
            or any(type(cost) is not int or cost < 0 for day in days for cost in day.offers)):
        raise ValueError('예산 구간은 고정된 이전 지급액을 포함한 정수 원 단위여야 합니다.')

    # Below the smallest missed affordability point, every prior debit is identical.
    # Replaying that first changed budget is necessary because later balances can diverge.
    result = []
    start = lower
    while start <= upper:
        if len(result) == MAX_PLATEAUS:
            raise ValueError('예산 구간에서 변경 지점이 너무 많습니다. 범위를 좁혀 다시 비교해 주세요.')
        outcome, next_break = _cash_path(days, start, installments, exclusive)
        end = min(upper, next_break - 1) if next_break is not None else upper
        result.append((start, end, outcome))
        start = end + 1
    return result
