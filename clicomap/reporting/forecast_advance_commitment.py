"""Compare advance cash commitments with a same-information service-day control."""
from dataclasses import replace

from clicomap.planning.forecast_advance_commitment import Service, Terms, normalize_notices, prepare_replay
from clicomap.planning.forecast_budget_frontier import MAX_PLATEAUS, Outcome
from clicomap.planning.forecast_decision import flags
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT, planned_accounts, validate_releases

from .forecast_action_rule_replay import CUSTOM
from . import forecast_pause_review as pause_review
from . import forecast_notice_review as notice_review
from . import forecast_notice_search as notice_dates
from . import forecast_notice_funding_review as notice_funding
from .forecast_vote_budget import budget_domain
from .forecast_vote_budget_trace import adjusted_releases
from .forecast_vote_replay import _saved_frames


ON_DAY = '시행일에 결정'
ADVANCE = '사전 확정'
UNCHANGED = '기존 예약 조건'
IMMEDIATE_REFUND = '당일 환급'
EARLY_PAYMENT = '지급만 앞당김'
BOTH_EARLY = '지급 앞당김 + 당일 환급'
MOVED_METHODS = (EARLY_PAYMENT, BOTH_EARLY)

STATUS = {
    'rule': '경보 기준 미충족', 'calendar': '운영일 제외', 'priority': '같은 시행일의 다른 조치 우선',
    'decision_release': '확정일에 지급 전', 'decision_budget': '확정일 잔액 부족',
    'decision_refund': '확정일에 환급 대기', 'decision_release_refund': '확정일에 지급·환급 대기',
    'service_release': '시행일에 지급 전', 'service_budget': '시행일 잔액 부족',
    'service_refund': '시행일에 환급 대기', 'service_release_refund': '시행일에 지급·환급 대기',
    'cancelled': '재확인 후 취소', 'responded': '시행',
    'notice_cancelled': '공지 후 예약 취소', 'notice_avoided': '공지 후 예약 제외',
}


def _revision(doc, actions, variant, dates):
    frames = _saved_frames(doc, tuple(dict.fromkeys(variant['action_models'].values())), horizon=1)
    output = {}
    for action in actions:
        key = action['action']
        source = frames[variant['action_models'][key]]
        if source['date'].dt.strftime('%Y-%m-%d').tolist() != dates:
            raise ValueError('시행일 재확인에 사용할 같은 날짜의 전날 관측 예보가 필요합니다.')
        condition = dict(doc['decision'], **(action['trigger'] or {}))
        _, alarms, _ = flags(source, condition, variant['rules'][key])
        output[key] = dict(zip(dates, map(bool, alarms), strict=True))
    return output


def _services(doc, comparison, *, recheck):
    variant = comparison['variants'][CUSTOM]
    if 'action_models' not in variant:
        raise ValueError('사전 확정에는 조치마다 보관 예보 한 개를 지정해 주세요.')
    rows = variant['daily']
    actions = comparison['budget_request']['actions']
    dates = [row['date'] for row in rows]
    revised = _revision(doc, actions, variant, dates) if recheck else {}
    return [Service(row['date'], key, row['observed_event'], row['actions'][key] != 'rule',
                    row['actions'][key] != 'calendar',
                    row.get('action_observation_dates', {}).get(key, row['latest_observation_date']),
                    key in revised and not revised[key][row['date']])
            for row in rows for key in comparison['actions']]


def _goal_profile(run, lower, cap, target, ordinary, final):
    amount, spans = lower, []
    for _ in range(MAX_PLATEAUS):
        result = run(amount, final)
        breakpoint = result['next_budget_krw']
        upper = cap if breakpoint is None else min(cap, breakpoint - 1)
        outcome = Outcome(result['high'], result['ordinary'], result['spent_krw'])
        if outcome.events >= target and (ordinary is None or outcome.ordinary <= ordinary):
            if spans and spans[-1][1] + 1 == amount:
                spans[-1] = (spans[-1][0], upper)
            else:
                spans.append((amount, upper))
        if upper == cap:
            return spans
        amount = upper + 1
    raise ValueError('예산에 따라 확정과 집행이 바뀌는 지점이 너무 많습니다. 더 좁은 범위에서 비교해 주세요.')


def move_installments(releases, moves):
    """Map each original installment exactly once and merge only within an account."""
    dates = {(move['source'], move['account']): move['target'] for move in moves}
    payments = {}
    for row in releases:
        source = row['date'], row['account']
        target = dates.get(source, row['date']), row['account']
        payments[target] = payments.get(target, 0) + row['amount_krw']
    return [dict(date=when, account=key, amount_krw=amount) for (when, key), amount in sorted(payments.items())]


def _validate_moves(request, moves, start, end):
    accounts = planned_accounts(request)
    releases = validate_releases(request.get('releases'), accounts, start=start, end=end)
    known = {(row['date'], row['account']) for row in releases}
    sources = {(row['source'], row['account']) for row in moves}
    if len(sources) != len(moves) or not sources <= known or any(row['target'] == row['source'] for row in moves):
        raise ValueError('저장된 지급 건마다 기존과 다른 새 지급일을 하나씩 알려주세요.')
    validate_releases(move_installments(releases, moves), accounts, start=start, end=end)


def _funding_runner(request, events, terms, costs, changes, notice, moves=()):
    prepared = prepare_replay(events, terms, costs, changes=changes, notice=notice)

    def run(budget, flexible=None, *, evidence_day=None):
        releases = adjusted_releases(request, budget)
        if moves:
            releases = move_installments(releases, moves)
        return prepared(budget, funding=request.get('funding'), releases=releases,
                        exclusive=request['allocation'] == 'exclusive', flexible_after=flexible, evidence_day=evidence_day)

    return run


def explain_notice_edge(doc, comparisons, current, review, edge):
    from . import forecast_notice_budget_edge

    def evaluate(notices, amounts):
        for model, comparison in comparisons.items():
            request = comparison['budget_request']
            costs = {item['action']: item['daily_cost_krw'] for item in request['actions']}
            extended = notice_funding.extend_request(request, current['amount'], review['budget_review']['upper'])
            services = _services(doc, comparison, recheck=current['recheck'])
            evaluate_budget = _funding_runner(extended, services, current['terms'], costs, current['changes'],
                                              notices, current.get('payout_moves', ()))
            observed = {row['date']: row['observed'] for row in comparison['variants'][CUSTOM]['daily']}
            yield model, evaluate_budget(amounts[0]), evaluate_budget(amounts[1]), observed

    return forecast_notice_budget_edge.build(review, edge, evaluate)


def compare(doc, comparison, terms, *, recheck, amount=None, target=None, max_ordinary=None, changes=(), payout_moves=(),
            pause_reference=None, notice=None, notice_search=None, notice_budget=None, notice_case_amount=None, keep_notice_trace=False):
    if type(recheck) is not bool:
        raise ValueError('시행일에 전날 관측 예보로 다시 확인할지 알려주세요.')
    if target is not None and (type(target) is not int or not 0 <= target <= 999
            or max_ordinary is not None and (type(max_ordinary) is not int or not 0 <= max_ordinary <= 999)):
        raise ValueError('고농도일 최소 대응과 평상시 대응 상한을 확인해 주세요.')
    request = comparison['budget_request']
    if 'per_alert_budget_krw' in request:
        raise ValueError('발령일별 한도와 사전 예약·취소를 함께 계산하려면 예약금과 환급을 어느 날짜의 한도에 적용할지 정해야 합니다. 현재 결과에서는 발령일별 한도를 적용한 당일 시행 일정을 확인할 수 있습니다.')
    lower, cap, final = budget_domain(request)
    current = cap if amount is None else amount
    installments = adjusted_releases(request, current)
    costs = {item['action']: item['daily_cost_krw'] for item in request['actions']}
    services = _services(doc, comparison, recheck=recheck)
    if not services:
        raise ValueError('사전 확정을 비교할 시행일이 없습니다.')
    notices = normalize_notices(notice, costs, services[0].day, services[-1].day)
    if notice_search is not None and not notices:
        raise ValueError('공지일 후보를 비교할 기존 중단 공지를 먼저 알려주세요.')
    if notice_budget is not None and notice_search is None:
        raise ValueError('증액을 검토할 공지일 후보를 먼저 알려주세요.')
    extended = notice_funding.extend_request(request, current, notice_budget) if notice_budget is not None else None
    if notice_case_amount is not None and (notice_search is None or notice_budget is not None):
        raise ValueError('공지일 후보를 비교할 한 금액을 알려주세요.')
    if notice_case_amount is not None and (type(notice_case_amount) is not int or notice_case_amount < current):
        raise ValueError(f'공지일 부담을 비교할 총예산은 기존 {current:,}원 이상으로 알려주세요.')
    fixed_request = notice_funding.extend_request(request, current, notice_case_amount) if notice_case_amount is not None else None
    payout_moves = tuple(payout_moves)
    if payout_moves:
        _validate_moves(request, payout_moves, services[0].day, services[-1].day)
    day_control = dict.fromkeys(costs, Terms(0, 0, 0))
    changes = tuple(changes)
    delays = {key: term.refund_delay_days for key, term in terms.items() if term.refund_delay_days}
    immediate = {key: replace(term, refund_delay_days=0) for key, term in terms.items()} if delays else terms

    def flexible_date(shift_payouts):
        if shift_payouts:
            changed = next((row['target'] for row in payout_moves
                            if (row['source'], row['account']) == (final, SHARED_ACCOUNT)), None)
            if changed is not None:
                return changed
        return final or services[0].day

    def compare_method(method_terms, amendments=(), *, shift_payouts=False, events=services, announcement=None,
                       budget_profile=True):
        run = _funding_runner(request, events, method_terms, costs, amendments, announcement,
                              payout_moves if shift_payouts else ())
        current_result = run(current)
        if target is not None and budget_profile:
            current_result['intervals'] = _goal_profile(run, lower, cap, target, max_ordinary, flexible_date(shift_payouts))
        return current_result

    result = dict(amount=current, lower=lower, cap=cap, recheck=recheck, target=target, max_ordinary=max_ordinary,
                  terms=terms, changes=changes, refund_delays=delays)
    calendars = pause_review.calendars(doc)
    if closures := {action: calendars[action]['closed_windows'] for action in costs
                    if calendars.get(action, {}).get('closed_windows')}:
        result['closures'] = closures
    if payout_moves:
        amounts = {(row['date'], row['account']): row['amount_krw'] for row in installments}
        result['payout_moves'] = [dict(row, amount_krw=amounts.get((row['source'], row['account']), 0)) for row in payout_moves]
        methods = {ADVANCE: compare_method(terms, changes), EARLY_PAYMENT: compare_method(terms, changes, shift_payouts=True)}
        if delays:
            methods[IMMEDIATE_REFUND] = compare_method(immediate, changes)
            methods[BOTH_EARLY] = compare_method(immediate, changes, shift_payouts=True)
    else:
        methods = {ON_DAY: compare_method(day_control)}
        if changes:
            methods[UNCHANGED] = compare_method(terms)
        if delays:
            methods[IMMEDIATE_REFUND] = compare_method(immediate, changes)
        methods[ADVANCE] = compare_method(terms, changes)
    if pause_reference is not None:
        original = pause_review.earlier_services(doc, services, costs, pause_reference)
        moved = bool(payout_moves)
        before = compare_method(terms, changes, shift_payouts=moved, events=original)
        result['pause_review'] = pause_review.summarize(before, methods[EARLY_PAYMENT if moved else ADVANCE], pause_reference)
    if notices:
        beforehand = [replace(item, operating=False) if any(row.covers(item.day, item.action) for row in notices) else item
                      for item in services]
        moved = bool(payout_moves)
        early = compare_method(terms, changes, shift_payouts=moved, events=beforehand)
        dated = compare_method(terms, changes, shift_payouts=moved, announcement=notices)
        result['notice_review'] = notice_review.build(notices, methods[EARLY_PAYMENT if moved else ADVANCE], early, dated)
        if notice_search is not None:
            def candidate(announcements):
                return compare_method(terms, changes, shift_payouts=moved, announcement=announcements, budget_profile=False)

            if fixed_request is not None and notice_case_amount != current:
                def at_fixed_budget(announcements):
                    run = _funding_runner(fixed_request, services, terms, costs, changes, announcements, payout_moves)
                    return run(notice_case_amount)

                candidate, dated = at_fixed_budget, at_fixed_budget(notices)
            result['notice_search'] = notice_dates.compare(notices, notice_search, dated, candidate,
                                                           keep_trace=keep_notice_trace)
            if extended is not None:
                used = 0

                def profile(announcements, goal, ordinary):
                    max_high = 0
                    least_ordinary = None
                    evaluate = _funding_runner(extended, services, terms, costs, changes, announcements, payout_moves)

                    def run(budget, flexible):
                        nonlocal used, max_high, least_ordinary
                        used += 1
                        if used > notice_funding.MAX_REPLAYS:
                            raise ValueError('검토할 공지일과 예산 구간이 많습니다. 후보 날짜나 총예산 상한을 좁혀 주세요.')
                        row = evaluate(budget, flexible)
                        max_high = max(max_high, row['high'])
                        if row['high'] >= goal:
                            least_ordinary = row['ordinary'] if least_ordinary is None else min(least_ordinary, row['ordinary'])
                        return row

                    intervals = _goal_profile(run, current, notice_budget, goal, ordinary, flexible_date(moved))
                    return dict(intervals=tuple(intervals), maximum_high=max_high, minimum_ordinary=least_ordinary)

                result['notice_search']['budget_review'] = notice_funding.assess(
                    result['notice_search'], services, terms, current, notice_budget, flexible_date(moved), profile)
    return dict(result, methods=methods)
