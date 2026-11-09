"""Show confirmation cash and service settlement in a compact comparison."""
import csv
from io import StringIO
import json

import streamlit as st

from clicomap.assistant import forecast_advance_input as intake
from clicomap.assistant.forecast_action_rule_question import SUMMARY
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_advance_commitment import ADVANCE, EARLY_PAYMENT, IMMEDIATE_REFUND, MOVED_METHODS

from .forecast_policy_budget_view import _table, _won


STATUS = {
    'rule': '경보 기준 미충족', 'calendar': '운영일 제외', 'priority': '같은 시행일의 다른 조치 우선',
    'decision_release': '확정일에 지급 전', 'decision_budget': '확정일 잔액 부족',
    'decision_refund': '확정일에 환급 대기', 'decision_release_refund': '확정일에 지급·환급 대기',
    'service_release': '시행일에 지급 전', 'service_budget': '시행일 잔액 부족',
    'service_refund': '시행일에 환급 대기', 'service_release_refund': '시행일에 지급·환급 대기',
    'cancelled': '재확인 후 취소', 'responded': '시행',
    'notice_cancelled': '공지 후 예약 취소', 'notice_avoided': '공지 후 예약 제외',
}


def _applied(row):
    return ' · '.join(f'{when} {intake.revision_input.LABELS[basis]}' for when, basis in row.get('applied_revisions', ()))


def _status(value, row):
    if row['status'] == 'calendar' and any(first <= row['day'] <= last
            for first, last in value.get('closures', {}).get(row['action'], ())):
        return '지정 중단일'
    return STATUS[row['status']]


def export(value):
    stream = StringIO(newline='')
    output = csv.writer(stream)
    moves = value.get('payout_moves', ())
    move_fields = {0: [], 1: ['이동할 재원', '기존 지급일', '새 지급일']}.get(len(moves), ['지급 변경 목록(JSON)'])

    def payment(method, *, amounts=False):
        extra = int(amounts and len(moves) == 1)
        if not moves or method not in MOVED_METHODS:
            return [''] * (len(move_fields) + extra)
        if len(moves) > 1:
            return [json.dumps([row if amounts else {key: row[key] for key in ('source', 'target', 'account')}
                                for row in moves], ensure_ascii=False)]
        move = moves[0]
        result = [intake.payout_input.account_label(move['account']), move['source'], move['target']]
        return result + ([move['amount_krw']] if extra else [])

    if value['target'] is not None and 'focus' not in value:
        output.writerow(['방식', '최소 고농도 대응일', '최대 평상시 대응일', '충족 시작(원)', '충족 끝(원)', *move_fields])
        for method, record in value['methods'].items():
            for first, last in record['intervals'] or [(None, None)]:
                output.writerow([intake.method_label(method, value), value['target'], value['max_ordinary'], first, last, *payment(method)])
    else:
        output.writerow(['방식', '총예산(원)', '시행일', '조치', '실측 고농도일', '마지막 사용 관측일', '확정일',
                         '확정일 사용 가능액(원)', '시행일 사용 가능액(원)', '예약금(원)', '환급액(원)',
                         '해당 조치 순집행액(원)', '결과', '적용한 변경일과 기준', '계약상 예약금(원)', '계약상 환급액(원)',
                         '환급 입금 예정일', '분석 기간에 입금된 환급(원)', '확정일 환급 대기액(원)', '확정일 다음 환급일',
                         '시행일 환급 대기액(원)', '시행일 다음 환급일', *move_fields,
                         *(['앞당긴 지급액(원)' if moves[0]['target'] < moves[0]['source'] else '변경한 지급액(원)'] if len(moves) == 1 else [])])
        for method, record in value['methods'].items():
            for row in record['rows']:
                if value.get('focus') and row['day'] != value['focus']:
                    continue
                output.writerow([intake.method_label(method, value), value['amount'], row['day'], RESPONSE_ACTIONS[row['action']],
                    '예' if row['observed_high'] else '아니요', row['as_of'], row['decision_day'], row.get('decision_available_krw'),
                    row.get('service_available_krw'), row['hold_krw'], row['refund_krw'], row['spent_krw'], _status(value, row),
                    _applied(row), row.get('planned_hold_krw'), row.get('planned_refund_krw'),
                    row.get('refund_credit_day'), row.get('refund_credited_krw', 0), row.get('decision_pending_refund_krw', 0),
                    row.get('decision_next_refund_day'), row.get('service_pending_refund_krw', 0), row.get('service_next_refund_day'),
                    *payment(method, amounts=True)])
    return stream.getvalue().encode('utf-8-sig')


def _payout_day(methods, value, day):
    actions = {row['action']: {} for row in methods[ADVANCE]['rows'] if row['day'] == day}
    for method, record in methods.items():
        for row in record['rows']:
            if row['day'] != day:
                continue
            label = intake.method_label(method, value)
            balance = []
            for field, title in (('decision_available_krw', '확정'), ('service_available_krw', '시행')):
                if field in row:
                    balance.append(f'{title} {_won(row[field])}')
            actions[row['action']][label] = ' · '.join([_status(value, row), *balance])
    _table([{'조치': RESPONSE_ACTIONS[key], **outcomes} for key, outcomes in actions.items()],
           label='지급·환급 조합별 시행 여부와 잔액')


def render(value, identity):
    from .conversation_workspace import _queue

    if 'notice_search' in value:
        from .forecast_notice_search_view import render as render_search

        render_search(value, identity)
        return
    if review := value.get('model_review'):
        from .forecast_advance_models_view import render as render_models

        render_models(review, identity)
        return
    if 'notice_review' in value:
        from .forecast_notice_review_view import render as render_notice

        render_notice(value, identity)
        return
    if 'pause_review' in value:
        from .forecast_pause_review_view import render as render_pause

        render_pause(value, identity)
        return
    methods = value['methods']
    rows = methods[ADVANCE]['rows']
    st.caption(f'같은 예산 {_won(value["amount"])} · '
               + ('전날 관측 예보로 시행 전 재확인' if value['recheck'] else '처음 경보로 시행 결정'))
    changes = value['changes']
    delays = value['refund_delays']
    if closures := value.get('closures'):
        action, spans = next(iter(closures.items()))
        first, last = spans[0]
        further = sum(map(len, closures.values())) - 1
        when = first if first == last else f'{first}–{last}'
        st.caption(f'{RESPONSE_ACTIONS[action]} 중단 · {when}' + (f' 외 {further}건' if further else ''))
    moves = value.get('payout_moves', ())
    if len(moves) == 1:
        move = moves[0]
        account = intake.payout_input.account_label(move['account'])
        schedule = f'{move["source"]} → {move["target"]}'
        amount = '' if value['target'] is not None else f' {_won(move["amount_krw"])}'
        st.caption(f'{account}{amount} · 지급 {schedule}')
    elif moves:
        with st.popover(f'지급일 상세 · {len(moves)}건'):
            show_amount = value['target'] is None
            if not show_amount:
                st.caption('비교할 예산에 따라 기존 마지막 공통 지급 건의 금액을 조정합니다.')
            st.table([{'재원': intake.payout_input.account_label(row['account']), '기존 → 변경': f'{row["source"]} → {row["target"]}',
                       **({'금액': _won(row['amount_krw'])} if show_amount else {})} for row in moves])
    if delays:
        timing = ' · '.join(f'{RESPONSE_ACTIONS[key]} {days}일' for key, days in delays.items())
        st.caption(f'{"기존 환급 일정" if moves else "취소 후 환급 입금까지"} · {timing} (달력일)')
    if changes:
        first_change = changes[0]
        further = f' 외 {len(changes)-1}건' if len(changes) > 1 else ''
        st.caption(f'{first_change.effective}부터 {RESPONSE_ACTIONS[first_change.action]}의 '
                   f'{intake.revision_input.LABELS[first_change.basis]} 기준 변경{further}')
        if any(change.basis == 'service' for change in changes):
            st.caption('시행일 기준 변경은 예약할 때 새 조건을 알고 있었다고 가정합니다.')
    day = value.get('focus')
    if day and moves:
        st.caption(f'시행일 {day} · 확정일과 시행일의 사용 가능액')
        _payout_day(methods, value, day)
    elif day:
        st.caption(f'시행일 {day} · 사전 확정 내역')
        proof = []
        immediate = {row['action']: row['status'] for row in methods.get(IMMEDIATE_REFUND, {}).get('rows', ()) if row['day'] == day}
        for row in rows:
            if row['day'] != day:
                continue
            committed = row['decision_day']
            if 'decision_available_krw' in row:
                committed += f' · 잔액 {_won(row["decision_available_krw"])} · 예약 {_won(row["hold_krw"])}'
            if row.get('decision_pending_refund_krw'):
                committed += f' · 대기 {_won(row["decision_pending_refund_krw"])} · 다음 입금 {row["decision_next_refund_day"][5:]}'
            if changes:
                committed += ' · ' + (_applied(row) or '기존 조건')
            settled = _status(value, row)
            if 'service_available_krw' in row:
                settled += f' · 잔액 {_won(row["service_available_krw"])}'
            if row.get('service_pending_refund_krw'):
                settled += f' · 대기 {_won(row["service_pending_refund_krw"])} · 다음 입금 {row["service_next_refund_day"][5:]}'
            if row['refund_krw']:
                settled += f' · 환급 {_won(row["refund_krw"])} ({row["refund_credit_day"][5:]})'
            if row['action'] in immediate and immediate[row['action']] != row['status']:
                settled += f' · 당일 환급안 {STATUS[immediate[row["action"]]]}'
            proof.append({'조치': RESPONSE_ACTIONS[row['action']], '예정 확정일과 잔액': committed, '시행일 판정과 잔액': settled})
        _table(proof, label='시행일과 사전 확정일의 현금 근거')
    elif value['target'] is not None:
        goal = f'고농도일 {value["target"]}일 이상'
        if value['max_ordinary'] is not None:
            goal += f' · 평상시 {value["max_ordinary"]}일 이하'
        st.caption(goal)
        _table([{'방식': intake.method_label(method, value), '최소 예산': _won(row['intervals'][0][0]) if row['intervals'] else '목표 미충족'}
                for method, row in methods.items()], label='사전 확정과 시행일 결정의 최소 예산')
    else:
        _table([{'방식': intake.method_label(method, value), '고농도 / 평상시': f'{row["high"]} / {row["ordinary"]}일',
                 '순집행액': _won(row['spent_krw'])} for method, row in methods.items()],
               label='사전 확정과 시행일 결정의 대응 비교')
        advanced = methods[ADVANCE]
        if moves:
            st.caption('예보와 예약 조건은 동일합니다. 고농도와 평상시는 관측값으로 구분합니다.')
        elif delays:
            st.caption(f'기간 내 환급 {_won(advanced["refunded_krw"])} · 종료일 미입금 {_won(advanced["pending_refund_krw"])}')
            st.caption('순집행액은 입금 대기 환급까지 차감한 금액입니다. 대기액은 입금일부터 사용할 수 있습니다.')
        else:
            st.caption(f'반환된 예약금 {_won(advanced["refunded_krw"])} · 취소 뒤 남은 비용 {_won(advanced["cancellation_cost_krw"])}')
            st.caption('재확인 또는 잔액 부족으로 취소되면 입력한 환급액을 적용합니다. 분석 시작일 전 지급액은 0원으로 두었습니다.')
    options = st.columns(3 if value.get('pause_available') else 2)
    first, second = options[:2]
    if value.get('pause_available'):
        options[2].button('중단 전후 비교', key='advance_pause_' + identity, on_click=_queue, args=(intake.PAUSE_COMPARISON,))
    if day:
        first.button('사전 확정 결과', key='advance_results_' + identity, on_click=_queue, args=(intake.SUMMARY,))
    else:
        example = None
        if value.get('closures'):
            example = next((row for row in rows if _status(value, row) == '지정 중단일'), None)
        if moves and example is None:
            variants = [variant['rows'] for method, variant in methods.items() if method != ADVANCE]
            example = next((baseline for baseline, *options in zip(rows, *variants, strict=True)
                            if any(option['status'] != baseline['status'] for option in options)), None)
            if example is None:
                example = next((baseline for baseline, early in zip(rows, methods[EARLY_PAYMENT]['rows'], strict=True)
                                if baseline.get('decision_available_krw') != early.get('decision_available_krw')), None)
        if example is None and delays:
            example = next((row for row in rows if 'refund' in row['status']), None)
        if example is None and changes:
            example = next((row for row in rows if row.get('applied_revisions') and row['hold_krw']), None)
        if example is None:
            example = next((row for row in rows if row['refund_krw']), None)
        if example is None:
            example = next((row for row in rows if row['status'].startswith('decision_')), None)
        if example:
            first.button(f'{example["day"][5:]} 근거', key='advance_day_' + identity,
                         on_click=_queue, args=(f'{example["day"]} 근거 보기',))
        if value['target'] is None:
            second.button('최소 예산', key='advance_budget_' + identity, on_click=_queue, args=(intake.MINIMUM,))
    download, models_button, back = st.columns(3)
    download.download_button('CSV 저장', export(value), 'forecast-advance-commitment.csv', 'text/csv',
                             key='advance_csv_' + identity, on_click='ignore')
    models_button.button('예보별 결과 비교', key='advance_models_' + identity, on_click=_queue, args=(intake.MODEL_COMPARISON,))
    back.button('관측 시점 비교', key='advance_back_' + identity, on_click=_queue, args=(SUMMARY,))
