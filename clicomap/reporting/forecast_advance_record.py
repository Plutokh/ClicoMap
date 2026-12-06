"""Numeric substitutions from the actual reservation and settlement cash ledger."""
from collections import Counter
from copy import deepcopy

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_advance_commitment import ADVANCE, BOTH_EARLY, EARLY_PAYMENT, IMMEDIATE_REFUND, MOVED_METHODS, ON_DAY, compare
from .worked_model import EquationValue, _matched


def _columns(doc, base, report, method, cash, label, request, variant):
    focus = report.get('focus')
    rows = [row for row in cash['rows'] if not focus or row['day'] == focus]
    completed = [row for row in rows if row['status'] == 'responded']
    cancelled = [row for row in rows if row['status'] != 'responded']
    performed = sum(row['spent_krw'] for row in completed)
    holds = sum(row['hold_krw'] for row in cancelled)
    refunds = sum(row['refund_krw'] for row in cancelled)
    retained = sum(row['spent_krw'] for row in cancelled)
    spent = sum(row['spent_krw'] for row in rows)
    if not focus and spent != cash['spent_krw']:
        raise ValueError('시행·취소 원장 합계와 순집행액이 다릅니다.')
    counts = Counter(row['action'] for row in completed)
    rates = {row['action']: row['daily_cost_krw'] for row in rows}
    total_days = len({row['day'] for row in completed})
    high = len({row['day'] for row in completed if row['observed_high']})
    observed = len({row['day'] for row in rows if row['observed_high']})
    period = focus or f"{doc['start']}~{doc['end']}"
    funding = request.get('funding', {})
    reserves = funding.get('reserves_krw', {})
    accounts = ''
    if reserves:
        accounts = ' · ' + ' / '.join(f'{RESPONSE_ACTIONS[key]} 전용 {amount:,}원' for key, amount in reserves.items())
        accounts += f" / 공통 {request['budget_krw']-sum(reserves.values()):,}원"
        accounts += ' · 부족분 공통 보충' if funding['top_up'] == 'shared' else ' · 전용액만 사용'
    inputs = [EquationValue('지역·시행일 범위', f"{doc['region_name']} · {period}"),
              EquationValue('총예산 · 비교 방식', f"{request['budget_krw']:,}원 · {label}"+accounts)]
    for key, cost in rates.items():
        term = report['terms'][key]
        lead, hold, refund = (0, 0, 0) if method == ON_DAY else (term.lead_days, term.hold_krw, term.refund_krw)
        delay = 0 if method in (ON_DAY, IMMEDIATE_REFUND, BOTH_EARLY) else term.refund_delay_days
        terms = f'일당 {cost:,}원 · {lead}일 전 확정 · 예약 {hold:,}원 · 취소 환급 {refund:,}원'
        if delay:
            terms += f' · {delay}일 뒤 입금'
        from clicomap.planning.forecast_operating_days import describe

        if calendar := request.get('availability', {}).get(key):
            terms += ' · '+describe(calendar)
        if key in base['action_clocks']:
            terms += f" · {base['action_clocks'][key]}일 전 관측까지"
        from .forecast_action_rule_replay import short_model

        terms += ' · '+short_model(base['action_models'][key])
        if method != ON_DAY and method != '기존 예약 조건':
            from clicomap.assistant.forecast_advance_revision_input import LABELS

            terms += ''.join(f' / {row.effective} {LABELS[row.basis]}'
                             + (f' 예약 {row.hold_krw:,}원' if row.hold_krw is not None else '')
                             + (f' 환급 {row.refund_krw:,}원' if row.refund_krw is not None else '')
                             for row in report['changes'] if row.action == key)
        if variant in ('예약 전 공지', '지정일 공지'):
            for notice in report['notice_review']['notices']:
                if notice.action == key:
                    when = '예약 전' if variant == '예약 전 공지' else notice.announced
                    terms += f' / {when} 공지 · {notice.start}~{notice.end} 중단'
        inputs.append(EquationValue(RESPONSE_ACTIONS[key]+' · 입력 가정', terms))
    from .forecast_action_rule_replay import CUSTOM, rule_label

    inputs.append(EquationValue('예보·발동·시행 전 확인', ' · '.join(filter(None, (
        base['selected'], rule_label(base['variants'][CUSTOM]['rules']),
        '전날 관측 예보로 시행일 재확인' if report['recheck'] else '처음 경보로 시행 결정')))))
    if request.get('releases'):
        inputs.append(EquationValue('적용 지급일 · 계정·금액', ' / '.join(
            f"{row['date']} {RESPONSE_ACTIONS.get(row['account'], '공통')} {row['amount_krw']:,}원"
            for row in request['releases'])))
    counts_expr = ' + '.join(f'{counts[key]}일 × {rates[key]:,}원' for key in rates if counts[key]) or '0원'
    equations = [
        _matched('완료한 시행비', f'{counts_expr} = {performed:,}원',
                 sum(counts[key]*rates[key] for key in rates), performed, '원', 0),
        _matched('취소·미시행 후 남은 비용', f'{holds:,} − 환급 예정 {refunds:,} = {retained:,}원',
                 holds-refunds, retained, '원', 0),
        _matched('순집행액 · 시행비 + 취소비', f'{performed:,} + {retained:,} = {spent:,}원',
                 performed+retained, spent, '원', 0)]
    last = cash['balances'][-1]
    cash_sum = sum(last[key] for key in ('available_krw', 'held_krw', 'pending_refund_krw', 'spent_krw'))
    equations.append(_matched('기간말 재원 검산 · 가용+예약+환급대기+순집행',
        f"{last['available_krw']:,} + {last['held_krw']:,} + {last['pending_refund_krw']:,} + {last['spent_krw']:,} = {last['released_krw']:,}원",
        cash_sum, last['released_krw'], '원', 0))
    outputs = [EquationValue('관측 고농도일 대응', f'{high} / {observed}일'),
               EquationValue('전체 대응일 · 평상시 포함', f'{total_days}일'),
               EquationValue('순집행액 · 입력비용 가정', f'{spent:,}원'),
               EquationValue('취소·미시행 비용', f'{retained:,}원')]
    if focus:
        credited = sum(row.get('refund_credited_krw', 0) for row in rows)
        pending = sum(row['refund_krw']-row.get('refund_credited_krw', 0) for row in rows)
        outputs.append(EquationValue('해당 시행분 환급 · 기간 내 입금 / 말일 대기', f'{credited:,}원 / {pending:,}원'))
    else:
        outputs.append(EquationValue('환급 · 기간 내 입금 / 말일 대기',
            f"{cash['refunded_krw']:,}원 / {cash['pending_refund_krw']:,}원"))
    balance = next((row for row in cash['balances'] if row['date'] == focus), None)
    if balance is not None:
        released, spent_to_date, held, pending_refund, available = (balance[key] for key in (
            'released_krw', 'spent_krw', 'held_krw', 'pending_refund_krw', 'available_krw'))
        inputs.append(EquationValue('선택일 종료 기준',
            f'{focus} · 누적 지급 {released:,}원 · 누적 순집행 {spent_to_date:,}원'))
        equations.append(_matched('선택일 가용액 · 지급−집행−예약−환급대기',
            f'{released:,} − {spent_to_date:,} − {held:,} − {pending_refund:,} = {available:,}원',
            released-spent_to_date-held-pending_refund, available, '원', 0))
        outputs.append(EquationValue('선택일 가용 재원',
            f'가용 {available:,}원 · 예약 중 {held:,}원 · 환급 대기 {pending_refund:,}원'))
    outputs.append(EquationValue('기간말 전체 가용 현금', f"{last['available_krw']:,}원"))
    stats = dict(observed_events=observed, events_served=high, response_days=total_days, spent_krw=spent)
    metrics = [dict(label=label, value=stats[field], unit=unit) for label, field, unit in (
        ('관측 고농도일 대응', 'events_served', '일'), ('순집행액', 'spent_krw', '원'), ('전체 대응일', 'response_days', '일'))]
    return (inputs, equations, outputs), stats, rows, metrics


def _variants(report):
    if review := report.get('notice_review'):
        return review['runs'], '지정일 공지'
    if review := report.get('pause_review'):
        return review['runs'], '중단 변경 후'
    return report['methods'], EARLY_PAYMENT if report.get('payout_moves') else ADVANCE


def options(report):
    from clicomap.assistant.forecast_advance_input import method_label

    methods, _ = _variants(report)
    return {key: key if 'notice_review' in report or 'pause_review' in report else method_label(key, report)
            for key in methods}


def build(doc, choice, report, base, method=None, scenario_selection=None):
    """Project one actual method. Keep pending refunds out of available cash."""
    from .forecast_comparison_record import _request

    if report.get('notice_search') or report.get('model_review'):
        from .forecast_advance_scenarios import resolve

        selection = dict(scenario_selection or {})
        if method is not None:
            selection['method'] = method
        return resolve(doc, choice, report, base, **selection)

    methods, default = _variants(report)
    labels = options(report)
    method = method or default
    if method not in methods:
        raise ValueError('표시할 예약·환급 비교 방식을 확인해 주세요.')
    source = dict(choice=choice, report=report, base=base)
    cash = methods[method]
    amount = report['amount']
    if report['target'] is not None and not report.get('focus'):
        intervals = cash['intervals']
        if not intervals:
            return dict(prompt=f'{labels[method]} 방식은 현재 예산 범위에서 목표를 충족하지 못합니다.',
                        advance_source=source, advance_method=method)
        amount = intervals[0][0]
        current = compare(doc, base, report['terms'], recheck=report['recheck'], amount=amount,
                          changes=report['changes'], payout_moves=report.get('payout_moves', ()),
                          pause_reference=choice['action_rule_review']['advance'].get('pause_reference') if report.get('pause_review') else None,
                          notice=report.get('notice_review', {}).get('notices'))
        cash = _variants(current)[0][method]
    label = labels[method]
    if report.get('notice_search'):
        label += ' · 입력한 공지일 기준'
    if report['target'] is not None and not report.get('focus'):
        label += f" · 고농도 {report['target']}일 이상 최소예산"
        if report['max_ordinary'] is not None:
            label += f" · 평상시 {report['max_ordinary']}일 이하"
    request = _request(base['budget_request'], amount)
    from .forecast_vote_replay import _plan

    availability = _plan(doc, base['plan_id'])[-1]
    if availability:
        request['availability'] = deepcopy({key: value for key, value in availability.items() if key in base['actions']})
    if method == '중단 변경 전':
        before = report['pause_review']['closures']['before']
        availability = request.setdefault('availability', {})
        for key in base['actions']:
            calendar = availability.setdefault(key, {})
            calendar.pop('closed_windows', None)
            if key in before:
                calendar['closed_windows'] = deepcopy(before[key])
    actual_method = (EARLY_PAYMENT if report.get('payout_moves') else ADVANCE) if report.get('notice_review') or report.get('pause_review') else method
    if actual_method in MOVED_METHODS:
        from .forecast_advance_commitment import move_installments

        request['releases'] = move_installments(request['releases'], report['payout_moves'])
    columns, stats, rows, metrics = _columns(doc, base, report, actual_method, cash, label, request, method)
    daily = [dict(row, remaining_krw=amount-row['spent_krw']) for row in cash['balances']]
    return dict(label=label, method_id='forecast_advance', columns=columns, stats=stats, request=request,
                daily=daily, service_rows=rows, metrics=metrics, conditions=[], checks=[],
                advance_source=source, advance_method=method)


def select(doc, run, method):
    return build(doc, **run['advance_source'], method=method)


def from_ledger(doc, source, report, case, comparison, ledger, *, terms=None, focus=None):
    """Use a real replay's complete ledger; never infer one from changed rows."""
    from dataclasses import replace
    from .forecast_notice_funding_review import extend_request
    from .forecast_notice_review import DATED

    current = source['advance']
    request = extend_request(comparison['budget_request'], current['amount'], report['budget'])
    base = dict(comparison, budget_request=request)
    notices = tuple(replace(row, announced=day) for row, day in zip(report['notices'], case['dates'], strict=True))
    displayed = dict(amount=report['budget'], target=None, max_ordinary=None, focus=focus,
        terms=terms or current['terms'], changes=current['changes'], recheck=current['recheck'],
        refund_delays=current['refund_delays'], methods={DATED: ledger}, notice_review=dict(notices=notices, runs={DATED: ledger}))
    if current.get('payout_moves'):
        displayed['payout_moves'] = current['payout_moves']
    return build(doc, source['choice'], displayed, base, method=DATED)
