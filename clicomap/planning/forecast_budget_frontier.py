"""Exact response plateaus as the shared budget or final installment changes."""
from collections import defaultdict
from dataclasses import dataclass


MAX_PLATEAUS = 2_048


@dataclass(frozen=True)
class Offer:
    action: str
    cost: int


@dataclass(frozen=True)
class Day:
    date: str
    event: bool
    offers: tuple[int | Offer, ...]


@dataclass(frozen=True)
class Outcome:
    events: int
    ordinary: int
    spent: int
    funding_spent: tuple[tuple[str, int], ...] = ()
    episodes: int | None = None


def _cash_path(days, budget, installments, dedicated, reserved_by_date, exclusive, top_up, response_cohorts, daily_limit):
    """Return the result and the first additional budget that can change a decision."""
    final_date = installments[-1][0]
    fixed = dict(installments[:-1])
    reserved = dict.fromkeys(dedicated, 0)
    reserve_total = sum(dedicated.values())
    released = shared_spent = events = ordinary = 0
    next_break = None
    episode_hits = set()
    for date, event, offers in days:
        flexible = date >= final_date
        released = budget - reserve_total if flexible else released + fixed.get(date, 0)
        for action, amount in reserved_by_date.get(date, ()):
            reserved[action] += amount
        responded = False
        day_spent = 0
        for action, cost in offers:
            if daily_limit is not None and day_spent + cost > daily_limit:
                continue
            debit = min(reserved.get(action, 0), cost)
            remainder = cost - debit
            can_draw = top_up or action not in reserved
            if remainder and not can_draw:
                continue
            needed = shared_spent + remainder
            if needed <= released:
                if debit:
                    reserved[action] -= debit
                shared_spent = needed
                day_spent += cost
                responded = True
                if exclusive:
                    break
            elif flexible and (next_break is None or reserve_total + needed < next_break):
                next_break = reserve_total + needed
        if responded:
            events += event
            ordinary += not event
            if response_cohorts is not None and date in response_cohorts:
                episode_hits.add(response_cohorts[date])
    earmarked_spent = {action: amount - reserved[action] for action, amount in dedicated.items()}
    spending = tuple(sorted({'shared': shared_spent, **earmarked_spent}.items())) if dedicated else ()
    episodes = len(episode_hits) if response_cohorts is not None else None
    return Outcome(events, ordinary, shared_spent + sum(earmarked_spent.values()), spending, episodes), next_break


def plateaus(days, lower, upper, installments, *, exclusive=False, reserved_releases=(), top_up=True,
             response_cohorts=None, per_alert_budget_krw=None):
    """Follow every affordability breakpoint, preserving gaps and nonmonotone response."""
    if not days or any(a.date >= b.date for a, b in zip(days, days[1:])):
        raise ValueError('예산을 비교할 일별 기록은 날짜순이며 중복이 없어야 합니다.')
    dates = {day.date for day in days}
    if response_cohorts is not None and not response_cohorts.keys() <= {day.date for day in days if day.event}:
        raise ValueError('고농도 대응 목표의 날짜는 같은 원장의 관측 고농도일이어야 합니다.')
    if (not installments or any(a[0] >= b[0] for a, b in zip(installments, installments[1:]))
            or not {date for date, _ in installments} <= dates
            or any(type(value) is not int or value < 0 for _, value in installments)):
        raise ValueError('고정 지급과 마지막 지급 날짜·금액을 확인해 주세요.')
    dedicated = defaultdict(int)
    reserved_by_date = defaultdict(list)
    seen = set()
    for date, action, amount in reserved_releases:
        if (date not in dates or not action or action == 'shared' or type(amount) is not int or amount <= 0
                or (date, action) in seen):
            raise ValueError('전용 재원별 지급 날짜와 금액을 확인해 주세요.')
        seen.add((date, action))
        dedicated[action] += amount
        reserved_by_date[date].append((action, amount))
    normalized = [(day.date, day.event, tuple((offer.action, offer.cost) if isinstance(offer, Offer) else (None, offer)
                                            for offer in day.offers)) for day in days]
    fixed = sum(dedicated.values()) + sum(amount for _, amount in installments[:-1])
    if (type(lower) is not int or type(upper) is not int or not fixed <= lower <= upper <= 10**14
            or any(type(cost) is not int or cost < 0 for _, _, offers in normalized for _, cost in offers)):
        raise ValueError('예산 구간은 고정된 지급액을 포함한 정수 원 단위여야 합니다.')
    if per_alert_budget_krw is not None and (type(per_alert_budget_krw) is not int or not 0 <= per_alert_budget_krw <= 10**14):
        raise ValueError('발령일별 예산 상한은 0원 이상의 정수 원 단위입니다.')

    # Below the smallest missed affordability point, every prior debit is identical.
    # Replaying that first changed budget is necessary because later balances can diverge.
    result = []
    start = lower
    while start <= upper:
        if len(result) == MAX_PLATEAUS:
            raise ValueError('예산 구간에서 변경 지점이 너무 많습니다. 범위를 좁혀 다시 비교해 주세요.')
        outcome, next_break = _cash_path(normalized, start, installments, dedicated, reserved_by_date,
                                        exclusive, top_up, response_cohorts, per_alert_budget_krw)
        end = min(upper, next_break - 1) if next_break is not None else upper
        result.append((start, end, outcome))
        start = end + 1
    return result
