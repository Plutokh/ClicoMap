"""Simulate advance reservations and service-day settlement from a dated cash ledger."""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta

from .forecast_funding_schedule import SHARED_ACCOUNT, immediate_releases, planned_accounts, validate_releases


@dataclass(frozen=True)
class Terms:
    lead_days: int
    hold_krw: int
    refund_krw: int
    full_refund: bool = False
    refund_delay_days: int = 0


@dataclass(frozen=True)
class Revision:
    action: str
    effective: str
    basis: str
    hold_krw: int | None = None
    refund_krw: int | str | None = None


@dataclass(frozen=True)
class PauseNotice:
    action: str
    start: str
    end: str
    announced: str

    def covers(self, day, action):
        return action == self.action and self.start <= day <= self.end


MAX_NOTICES = 12


@dataclass(frozen=True)
class Service:
    day: str
    action: str
    high: bool
    alarm: bool
    operating: bool
    as_of: str
    cancel: bool = False


@dataclass(frozen=True)
class _Schedule:
    costs: dict
    entries: dict
    events: dict
    decisions: dict
    due: dict
    booked_terms: dict
    affected: dict
    refund_days: dict
    notice_refund_days: dict
    days: frozenset
    first: str
    last: str


def _day(value):
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError('시행·관측·지급일은 실제 연·월·일로 지정해 주세요.') from None
    if value != parsed.isoformat():
        raise ValueError('시행·관측·지급일은 실제 연·월·일로 지정해 주세요.')
    return parsed


def _valid_terms(spec, cost):
    return (isinstance(spec, Terms) and type(spec.lead_days) is int and 0 <= spec.lead_days <= 2
            and type(spec.hold_krw) is int and type(spec.refund_krw) is int
            and 0 <= spec.refund_krw <= spec.hold_krw <= cost
            and (spec.lead_days != 0 or spec.hold_krw == 0)
            and type(spec.full_refund) is bool and (not spec.full_refund or spec.refund_krw == spec.hold_krw)
            and type(spec.refund_delay_days) is int and 0 <= spec.refund_delay_days <= 30)


def _validate(services, terms, costs, accounts):
    if (not services or not costs or set(terms) != set(costs) or SHARED_ACCOUNT in costs
            or any(type(value) is not int or not 0 <= value <= 10**14 for value in costs.values())):
        raise ValueError('조치, 하루 비용, 총예산과 전용 재원을 확인해 주세요.')
    _validate_accounts(accounts, costs)
    for key, spec in terms.items():
        if not _valid_terms(spec, costs[key]):
            raise ValueError('확정일은 시행일·하루 전·이틀 전 중 하나이며, 환급액은 예약금 이하, 입금은 0~30일로 알려주세요.')


def _validate_accounts(accounts, costs):
    if (any(type(value) is not int or not 0 <= value <= 10**14 for value in accounts.values())
            or not set(accounts) - {SHARED_ACCOUNT} <= costs.keys()):
        raise ValueError('조치, 하루 비용, 총예산과 전용 재원을 확인해 주세요.')


def _revisions(changes, terms, costs, first, last):
    grouped, seen = defaultdict(list), set()
    if len(changes) > 24:
        raise ValueError('예약 조건 변경은 한 분석에서 최대 24건까지 지정할 수 있습니다.')
    for revision in changes:
        if (not isinstance(revision, Revision) or revision.action not in terms or revision.basis not in ('decision', 'service')
                or revision.hold_krw is None and revision.refund_krw is None):
            raise ValueError('조치, 변경일, 확정일 또는 시행일 기준과 변경 금액을 확인해 주세요.')
        effective = _day(revision.effective)
        first_day, last_day = first, last
        if revision.basis == 'decision':
            lead = timedelta(days=terms[revision.action].lead_days)
            first_day, last_day = first - lead, last - lead
        if not first_day <= effective <= last_day:
            raise ValueError(f'해당 조치의 변경일은 {first_day.isoformat()}부터 {last_day.isoformat()} 사이로 알려주세요.')
        key = revision.action, revision.effective
        if key in seen:
            raise ValueError('같은 조치의 같은 날짜 변경은 한 건으로 지정해 주세요.')
        for amount in (revision.hold_krw, None if revision.refund_krw == 'full' else revision.refund_krw):
            if amount is not None and (type(amount) is not int or not 0 <= amount <= costs[revision.action]):
                raise ValueError('변경하는 예약금과 환급액은 하루 비용 이내의 정수 원 단위여야 합니다.')
        seen.add(key)
        grouped[revision.action].append(revision)
    return {key: sorted(rows, key=lambda row: row.effective) for key, rows in grouped.items()}


def _effective_terms(original, changes, service_day, decision_day, cost):
    active = original
    applied = []
    for change in changes:
        anchor = decision_day if change.basis == 'decision' else service_day
        if anchor < change.effective:
            continue
        hold = active.hold_krw if change.hold_krw is None else change.hold_krw
        full = active.full_refund if change.refund_krw is None else change.refund_krw == 'full'
        refund = hold if full else active.refund_krw if change.refund_krw is None else change.refund_krw
        active = replace(active, hold_krw=hold, refund_krw=refund, full_refund=full)
        applied.append((change.effective, change.basis))
    if active.lead_days == 0 and active.hold_krw:
        raise ValueError(f'{service_day} 시행분은 시행일에 확정하므로 예약금을 0원으로 알려주세요.')
    if not _valid_terms(active, cost):
        raise ValueError(f'{service_day} 시행분의 환급액이 변경한 예약금보다 큽니다. 변경일과 함께 환급액을 알려주세요.')
    return active, applied


def _register(services, terms, costs, changes):
    entries, decision_days, service_days = {}, defaultdict(list), defaultdict(list)
    events, booked_terms = {}, {}
    revisions = {}
    if changes:
        if any(not isinstance(item, Service) for item in services):
            raise ValueError('시행일의 조치와 관측을 확인해 주세요.')
        calendar = [_day(item.day) for item in services]
        revisions = _revisions(changes, terms, costs, min(calendar), max(calendar))
    for item in services:
        if (not isinstance(item, Service) or item.action not in terms
                or any(type(flag) is not bool for flag in (item.high, item.alarm, item.operating, item.cancel))):
            raise ValueError('시행안의 조치, 관측 판정과 경보 조건을 확인해 주세요.')
        target = _day(item.day)
        original = terms[item.action]
        decision = (target - timedelta(days=original.lead_days)).isoformat()
        selected = revisions.get(item.action)
        current, applied = _effective_terms(original, selected, item.day, decision, costs[item.action]) if selected else (original, ())
        identity = item.day, item.action
        if identity in entries or (item.day in events and item.high != events[item.day]):
            raise ValueError('같은 시행일의 중복 조치와 실측 판정을 확인해 주세요.')
        _day(item.as_of)
        if item.as_of >= item.day or item.as_of > decision:
            raise ValueError('확정일보다 늦은 관측은 사전 확정에 사용할 수 없습니다.')
        events[item.day] = item.high
        booked_terms[identity] = current
        entries[identity] = dict(day=item.day, action=item.action, observed_high=item.high, as_of=item.as_of,
                                 decision_day=decision, daily_cost_krw=costs[item.action], hold_krw=0, refund_krw=0,
                                 spent_krw=0, status='rule' if not item.alarm else 'calendar' if not item.operating else None)
        if changes:
            entries[identity].update(planned_hold_krw=current.hold_krw, planned_refund_krw=current.refund_krw,
                                     applied_revisions=applied)
        if entries[identity]['status'] is None:
            decision_days[decision].append(item)
            service_days[item.day].append(item)
    if len(entries) != len(events) * len(costs):
        raise ValueError('모든 시행일에 같은 조치 목록과 관측이 필요합니다.')
    return entries, events, decision_days, service_days, booked_terms


def validate_notice(notice, costs, first, last):
    if not isinstance(notice, PauseNotice) or notice.action not in costs:
        raise ValueError('중단 공지를 적용할 조치를 확인해 주세요.')
    for day in (notice.announced, notice.start, notice.end):
        _day(day)
    if not first <= notice.announced <= notice.start <= notice.end <= last:
        raise ValueError('공지일은 중단 시작일 이전이나 당일로, 모든 날짜는 비교 기간 안에서 지정해 주세요.')


def normalize_notices(value, costs, first, last):
    if value is None:
        return ()
    candidates = (value,) if isinstance(value, PauseNotice) else value
    if not isinstance(candidates, (tuple, list)) or len(candidates) > MAX_NOTICES:
        raise ValueError(f'중단 공지는 한 번에 {MAX_NOTICES}건까지 비교할 수 있습니다.')
    for notice in candidates:
        validate_notice(notice, costs, first, last)
    return tuple(sorted(set(candidates), key=lambda item: (item.announced, item.start, item.action, item.end)))


def _accounts(budget, funding):
    if type(budget) is not int or not 0 <= budget <= 10**14:
        raise ValueError('예산은 0원 이상의 정수 원 단위로 지정해 주세요.')
    if funding is not None and (not isinstance(funding, dict) or set(funding) != {'reserves_krw', 'top_up'}
            or not isinstance(funding['reserves_krw'], dict) or funding['top_up'] not in ('shared', 'dedicated')
            or any(type(amount) is not int or amount <= 0 for amount in funding['reserves_krw'].values())
            or SHARED_ACCOUNT in funding['reserves_krw']):
        raise ValueError('공통 예산과 조치별 전용 재원을 확인해 주세요.')
    return planned_accounts(dict(budget_krw=budget, funding=funding or {}))


def _prepare(services, terms, costs, changes, notice):
    entries, events, decisions, due, booked_terms = _register(services, terms, costs, tuple(changes))
    first, last = min(events), max(events)
    notices = normalize_notices(notice, costs, first, last)
    affected = {item.announced: [] for item in notices}
    if notices:
        for identity, row in sorted(entries.items()):
            if row['status'] is None:
                applicable = next((item for item in notices if item.covers(*identity)), None)
                if applicable is not None:
                    row.update(notice_day=applicable.announced, notice_start=applicable.start, notice_end=applicable.end)
                    affected[applicable.announced].append(identity)

    rank = {action: index for index, action in enumerate(costs)}

    def order(item):
        return item.day, rank[item.action]

    entries = dict(sorted(entries.items(), key=lambda pair: (pair[0][0], rank[pair[0][1]])))
    decisions = {day: tuple(sorted(items, key=order)) for day, items in decisions.items()}
    due = {day: tuple(sorted(items, key=order)) for day, items in due.items()}
    refund_days = {key: (_day(key[0]) + timedelta(days=term.refund_delay_days)).isoformat()
                   for key, term in booked_terms.items() if term.refund_krw}
    notice_refund_days = {key: (_day(day) + timedelta(days=booked_terms[key].refund_delay_days)).isoformat()
                          for day, identities in affected.items() for key in identities if booked_terms[key].refund_krw}
    possible_credits = {day for credits in (refund_days, notice_refund_days) for key, day in credits.items()
                        if booked_terms[key].refund_delay_days and day <= last}
    days = frozenset(set(events) | decisions.keys() | affected.keys() | possible_credits)
    return _Schedule(costs, entries, events, decisions, due, booked_terms, affected, refund_days, notice_refund_days,
                     days, first, last)


def prepare_replay(services, terms, costs, *, changes=(), notice=None):
    """Build the fixed booking schedule once and return a runner for different funding."""
    services, costs = tuple(services), dict(costs)
    _validate(services, terms, costs, {})
    schedule = _prepare(services, terms, costs, changes, notice)

    def run(budget, *, funding=None, releases=None, exclusive=False, flexible_after=None, evidence_day=None):
        accounts = _accounts(budget, funding)
        _validate_accounts(accounts, costs)
        return _settle(schedule, budget, accounts, funding, releases, exclusive, flexible_after, evidence_day)

    return run


def replay(services, terms, costs, budget, *, funding=None, releases=None, exclusive=False, flexible_after=None, changes=(),
           notice=None, evidence_day=None):
    """Post receipts before cancellations, due settlements, and new reservations."""
    services = tuple(services)
    accounts = _accounts(budget, funding)
    _validate(services, terms, costs, accounts)
    schedule = _prepare(services, terms, costs, changes, notice)
    return _settle(schedule, budget, accounts, funding, releases, exclusive, flexible_after, evidence_day)


def _settle(schedule, budget, accounts, funding, releases, exclusive, flexible_after, evidence_day):
    first, last = schedule.first, schedule.last
    costs, events, booked_terms = schedule.costs, schedule.events, schedule.booked_terms
    ledger = {identity: row.copy() for identity, row in schedule.entries.items()}
    for row in ledger.values():
        if isinstance(row.get('applied_revisions'), list):
            row['applied_revisions'] = row['applied_revisions'].copy()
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
    awaiting = available.copy()
    refund_queue = defaultdict(list)
    held, occupied = {}, {}
    top_up = not funding or funding['top_up'] == 'shared'
    next_budget = None

    def cash_status(action, amount, when):
        nonlocal next_budget
        buckets = ([action] if action in accounts else []) + ([SHARED_ACCOUNT] if top_up or action not in accounts else [])
        balance = sum(available[key] for key in buckets)
        pending = sum(awaiting[key] for key in buckets)
        next_refund = min((date for date, entries in refund_queue.items()
                           if any(account in buckets for _, account, _ in entries)), default=None) if pending else None
        if amount <= balance:
            return buckets, balance, pending, next_refund, None
        if flexible_after is not None and when >= flexible_after and SHARED_ACCOUNT in buckets:
            breakpoint = budget + amount - balance
            next_budget = breakpoint if next_budget is None else min(next_budget, breakpoint)
        later = sum(unreleased[key] for key in buckets)
        if amount <= balance + pending:
            reason = 'refund'
        elif amount <= balance + later:
            reason = 'release'
        elif amount <= balance + later + pending:
            reason = 'release_refund'
        else:
            reason = 'budget'
        return buckets, balance, pending, next_refund, reason

    def record_cash(identity, stage, when, buckets, required):
        own = sum(held.get(identity, {}).get(key, 0) for key in buckets)
        committed = sum(parts.get(key, 0) for parts in held.values() for key in buckets)
        later = sum(unreleased[key] for key in buckets)
        paid = sum(accounts[key] for key in buckets) - later
        balance = sum(available[key] for key in buckets)
        pending = sum(awaiting[key] for key in buckets)
        spent = sum(net_spend[key] for key in buckets)
        if paid != balance + committed + pending + spent:
            raise RuntimeError('Eligible accounts must reconcile before each recorded cash check')
        ledger[identity].setdefault('cash_evidence', {})[stage] = dict(
            date=when, accounts=tuple(buckets), required_krw=required, paid_krw=paid, unreleased_krw=later,
            available_krw=balance, held_self_krw=own, held_other_krw=committed - own,
            pending_refund_krw=pending, spent_krw=spent,
        )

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

    def close(identity, spend, refund, *, cancelled_on=None):
        parts = held.pop(identity)
        amount = sum(parts.values())
        remaining = refund
        lag = booked_terms[identity].refund_delay_days
        dates = schedule.notice_refund_days if cancelled_on is not None else schedule.refund_days
        credit_day = dates[identity] if refund else None
        for index, (key, used) in enumerate(parts.items(), 1):
            returned = refund * used // amount if index < len(parts) else remaining
            if returned and lag:
                refund_queue[credit_day].append((identity, key, returned))
                awaiting[key] += returned
            else:
                available[key] += returned
            net_spend[key] += used - returned
            remaining -= returned
        for key, value in spend.items():
            net_spend[key] += value
        ledger[identity].update(refund_krw=refund, refund_credit_day=credit_day, refund_credited_krw=0 if lag else refund,
                                spent_krw=amount - refund + sum(spend.values()))

    def settle(item, when):
        identity = item.day, item.action
        record, term = ledger[identity], booked_terms[identity]
        remaining = costs[item.action] - record['hold_krw']
        buckets, balance, pending, next_refund, reason = cash_status(item.action, remaining, when)
        if item.day == evidence_day:
            record_cash(identity, 'service', when, buckets, remaining)
        record['service_available_krw'] = balance
        if pending:
            record.update(service_pending_refund_krw=pending, service_next_refund_day=next_refund)
        if reason:
            record['status'] = 'service_' + reason
            close(identity, {}, min(term.refund_krw, record['hold_krw']))
            return False
        close(identity, debit(buckets, remaining), 0)
        record['status'] = 'responded'
        return True

    balances = []
    for when in sorted(schedule.days | payouts.keys()):
        for identity, key, amount in refund_queue.pop(when, ()):
            available[key] += amount
            awaiting[key] -= amount
            ledger[identity]['refund_credited_krw'] += amount
        for key, amount in payouts[when]:
            available[key] += amount
            unreleased[key] -= amount
        for identity in schedule.affected.get(when, ()):
            if identity not in held:
                continue
            ledger[identity].update(status='notice_cancelled', cancelled_on=when)
            close(identity, {}, booked_terms[identity].refund_krw, cancelled_on=when)
            day, action = identity
            if occupied.get(day) == action:
                occupied.pop(day)
        settled = False
        reserved_today = [item for item in schedule.due.get(when, ()) if (item.day, item.action) in held]
        for item in reserved_today:
            identity = item.day, item.action
            if item.cancel:
                ledger[identity]['status'] = 'cancelled'
                close(identity, {}, booked_terms[identity].refund_krw)
        for item in reserved_today:
            if (item.day, item.action) in held:
                settled |= settle(item, when)
        occupied.pop(when, None)
        for item in schedule.decisions.get(when, ()):
            identity = item.day, item.action
            record, term = ledger[identity], booked_terms[identity]
            today = item.day == when
            if (notice_day := record.get('notice_day')) and when >= notice_day:
                record['status'] = 'notice_avoided'
            elif today and item.cancel:
                record['status'] = 'cancelled'
            elif exclusive and (settled if today else item.day in occupied):
                record['status'] = 'priority'
            elif today:
                held[identity] = {}
                settled |= settle(item, when)
                record['decision_available_krw'] = record['service_available_krw']
                if 'service_pending_refund_krw' in record:
                    record.update(decision_pending_refund_krw=record['service_pending_refund_krw'],
                                  decision_next_refund_day=record['service_next_refund_day'])
            else:
                buckets, balance, pending, next_refund, reason = cash_status(item.action, term.hold_krw, when)
                if item.day == evidence_day:
                    record_cash(identity, 'decision', when, buckets, term.hold_krw)
                record['decision_available_krw'] = balance
                if pending:
                    record.update(decision_pending_refund_krw=pending, decision_next_refund_day=next_refund)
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
        pending = sum(awaiting.values())
        spent = sum(net_spend.values())
        if released != cash + outstanding + pending + spent:
            raise RuntimeError('Released cash must equal available cash, active holds, pending refunds and net spending')
        balances.append(dict(date=when, released_krw=released, available_krw=cash,
                             held_krw=outstanding, pending_refund_krw=pending, spent_krw=spent))
    if held or any(row['status'] is None for row in ledger.values()):
        raise RuntimeError('Every accepted reservation must be settled')
    rows = list(ledger.values())
    responded = {row['day'] for row in rows if row['status'] == 'responded'}
    return dict(rows=rows, balances=balances, observed_high_days=sum(events.values()),
                high=sum(events[day] for day in responded), ordinary=sum(not events[day] for day in responded),
                spent_krw=sum(net_spend.values()), refunded_krw=sum(row.get('refund_credited_krw', 0) for row in rows),
                pending_refund_krw=sum(awaiting.values()),
                cancellation_cost_krw=sum(row['spent_krw'] for row in rows if row['status'] != 'responded'),
                spending_by_account=net_spend, next_budget_krw=next_budget)
