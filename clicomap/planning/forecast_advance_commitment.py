"""Simulate advance reservations and service-day settlement from a dated cash ledger."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from .forecast_funding_schedule import SHARED_ACCOUNT, immediate_releases, planned_accounts, validate_releases


@dataclass(frozen=True)
class Terms:
    lead_days: int
    hold_krw: int
    refund_krw: int


@dataclass(frozen=True)
class Service:
    day: str
    action: str
    high: bool
    alarm: bool
    operating: bool
    as_of: str
    cancel: bool = False


def _day(value):
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError('시행·관측·지급일은 실제 연·월·일로 지정해 주세요.') from None
    if value != parsed.isoformat():
        raise ValueError('시행·관측·지급일은 실제 연·월·일로 지정해 주세요.')
    return parsed


def _validate(services, terms, costs, accounts):
    if (not services or not costs or set(terms) != set(costs) or SHARED_ACCOUNT in costs
            or any(type(value) is not int or not 0 <= value <= 10**14 for value in costs.values())
            or any(type(value) is not int or not 0 <= value <= 10**14 for value in accounts.values())
            or not set(accounts) - {SHARED_ACCOUNT} <= set(costs)):
        raise ValueError('조치, 하루 비용, 총예산과 전용 재원을 확인해 주세요.')
    for key, spec in terms.items():
        if (not isinstance(spec, Terms) or type(spec.lead_days) is not int or not 0 <= spec.lead_days <= 2
                or type(spec.hold_krw) is not int or type(spec.refund_krw) is not int
                or not 0 <= spec.refund_krw <= spec.hold_krw <= costs[key]
                or spec.lead_days == 0 and spec.hold_krw):
            raise ValueError('확정일은 시행일·하루 전·이틀 전 중 하나이며, 환급액은 예약금 이하여야 합니다.')


def _register(services, terms, costs):
    rank = {action: index for index, action in enumerate(costs)}
    entries, decision_days, service_days = {}, defaultdict(list), defaultdict(list)
    events = {}
    for item in services:
        if (not isinstance(item, Service) or item.action not in terms
                or any(type(flag) is not bool for flag in (item.high, item.alarm, item.operating, item.cancel))):
            raise ValueError('시행안의 조치, 관측 판정과 경보 조건을 확인해 주세요.')
        target = _day(item.day)
        decision = (target - timedelta(days=terms[item.action].lead_days)).isoformat()
        identity = item.day, item.action
        if identity in entries or (item.day in events and item.high != events[item.day]):
            raise ValueError('같은 시행일의 중복 조치와 실측 판정을 확인해 주세요.')
        _day(item.as_of)
        if item.as_of >= item.day or item.as_of > decision:
            raise ValueError('확정일보다 늦은 관측은 사전 확정에 사용할 수 없습니다.')
        events[item.day] = item.high
        entries[identity] = dict(day=item.day, action=item.action, observed_high=item.high, as_of=item.as_of,
                                 decision_day=decision, daily_cost_krw=costs[item.action], hold_krw=0, refund_krw=0,
                                 spent_krw=0, status='rule' if not item.alarm else 'calendar' if not item.operating else None)
        if entries[identity]['status'] is None:
            decision_days[decision].append(item)
            service_days[item.day].append(item)
    if len(entries) != len(events) * len(costs):
        raise ValueError('모든 시행일에 같은 조치 목록과 관측이 필요합니다.')
    order = lambda item: (item.day, rank[item.action])
    return entries, events, decision_days, service_days, order


def replay(services, terms, costs, budget, *, funding=None, releases=None, exclusive=False, flexible_after=None):
    """Apply releases, cancellations, due settlements, and new reservations in that order."""
    services = tuple(services)
    if type(budget) is not int or not 0 <= budget <= 10**14:
        raise ValueError('예산은 0원 이상의 정수 원 단위로 지정해 주세요.')
    if funding is not None and (not isinstance(funding, dict) or set(funding) != {'reserves_krw', 'top_up'}
            or not isinstance(funding['reserves_krw'], dict) or funding['top_up'] not in ('shared', 'dedicated')
            or any(type(amount) is not int or amount <= 0 for amount in funding['reserves_krw'].values())
            or SHARED_ACCOUNT in funding['reserves_krw']):
        raise ValueError('공통 예산과 조치별 전용 재원을 확인해 주세요.')
    accounts = planned_accounts(dict(budget_krw=budget, funding=funding or {}))
    _validate(services, terms, costs, accounts)
    ledger, events, decisions, due, order = _register(services, terms, costs)
    first, last = min(events), max(events)
    if releases is None:
        installments = immediate_releases(first, accounts)
    elif not releases and budget == 0:
        installments = []
    else:
        installments = validate_releases(releases, accounts, start=first, end=last)
    if flexible_after is not None:
        _day(flexible_after)
        if not first <= flexible_after <= last:
            raise ValueError('조정할 공통 지급일은 분석 기간 안에 지정해 주세요.')
    payouts = defaultdict(list)
    for release in installments:
        payouts[release['date']].append((release['account'], release['amount_krw']))
    available = dict.fromkeys(accounts, 0)
    unreleased = accounts.copy()
    net_spend = available.copy()
    held, occupied = {}, {}
    top_up = not funding or funding['top_up'] == 'shared'
    next_budget = None

    def cash_status(action, amount, when):
        nonlocal next_budget
        buckets = ([action] if action in accounts else []) + ([SHARED_ACCOUNT] if top_up or action not in accounts else [])
        balance = sum(available[key] for key in buckets)
        if amount <= balance:
            return buckets, balance, None
        if flexible_after is not None and when >= flexible_after and SHARED_ACCOUNT in buckets:
            breakpoint = budget + amount - balance
            next_budget = breakpoint if next_budget is None else min(next_budget, breakpoint)
        later = sum(unreleased[key] for key in buckets)
        return buckets, balance, 'release' if amount <= balance + later else 'budget'

    def debit(buckets, amount):
        portions = {}
        for key in buckets:
            part = min(available[key], amount)
            if part:
                available[key] -= part
                portions[key] = part
                amount -= part
        if amount:
            raise RuntimeError('Approved commitment exceeds released cash')
        return portions

    def close(identity, spend, refund):
        parts = held.pop(identity)
        amount = sum(parts.values())
        remaining = refund
        for index, (key, used) in enumerate(parts.items(), 1):
            returned = refund * used // amount if index < len(parts) else remaining
            available[key] += returned
            net_spend[key] += used - returned
            remaining -= returned
        for key, value in spend.items():
            net_spend[key] += value
        ledger[identity].update(refund_krw=refund, spent_krw=amount - refund + sum(spend.values()))

    def settle(item, when):
        identity = item.day, item.action
        record, term = ledger[identity], terms[item.action]
        remaining = costs[item.action] - record['hold_krw']
        buckets, balance, reason = cash_status(item.action, remaining, when)
        record['service_available_krw'] = balance
        if reason:
            record['status'] = 'service_' + reason
            close(identity, {}, min(term.refund_krw, record['hold_krw']))
            return False
        close(identity, debit(buckets, remaining), 0)
        record['status'] = 'responded'
        return True

    schedule = sorted(set(events) | decisions.keys() | payouts.keys())
    balances = []
    for when in schedule:
        for key, amount in payouts[when]:
            available[key] += amount
            unreleased[key] -= amount
        settled = False
        reserved_today = sorted((item for item in due[when] if (item.day, item.action) in held), key=order)
        for item in reserved_today:
            identity = item.day, item.action
            if item.cancel:
                ledger[identity]['status'] = 'cancelled'
                close(identity, {}, terms[item.action].refund_krw)
        for item in reserved_today:
            if (item.day, item.action) in held:
                settled |= settle(item, when)
        occupied.pop(when, None)
        for item in sorted(decisions[when], key=order):
            identity = item.day, item.action
            record, term = ledger[identity], terms[item.action]
            today = item.day == when
            if today and item.cancel:
                record['status'] = 'cancelled'
            elif exclusive and (settled if today else item.day in occupied):
                record['status'] = 'priority'
            elif today:
                held[identity] = {}
                settled |= settle(item, when)
                record['decision_available_krw'] = record['service_available_krw']
            else:
                buckets, balance, reason = cash_status(item.action, term.hold_krw, when)
                record['decision_available_krw'] = balance
                if reason:
                    record['status'] = 'decision_' + reason
                    continue
                record['hold_krw'] = term.hold_krw
                held[identity] = debit(buckets, term.hold_krw)
                if exclusive:
                    occupied[item.day] = item.action
        outstanding = sum(sum(parts.values()) for parts in held.values())
        released = budget - sum(unreleased.values())
        cash = sum(available.values())
        spent = sum(net_spend.values())
        if released != cash + outstanding + spent:
            raise RuntimeError('Released cash must equal available cash, active holds and net spending')
        balances.append(dict(date=when, released_krw=released, available_krw=cash,
                             held_krw=outstanding, spent_krw=spent))
    if held or any(row['status'] is None for row in ledger.values()):
        raise RuntimeError('Every accepted reservation must be settled')
    rows = sorted(ledger.values(), key=lambda row: (row['day'], list(costs).index(row['action'])))
    responded = {row['day'] for row in rows if row['status'] == 'responded'}
    return dict(rows=rows, balances=balances, observed_high_days=sum(events.values()),
                high=sum(events[day] for day in responded), ordinary=sum(not events[day] for day in responded),
                spent_krw=sum(net_spend.values()), refunded_krw=sum(row['refund_krw'] for row in rows),
                cancellation_cost_krw=sum(row['spent_krw'] for row in rows if row['status'] != 'responded'),
                spending_by_account=net_spend, next_budget_krw=next_budget)
