"""A focused date table with the actual cash available in each timing variant."""
import streamlit as st

from clicomap.assistant.forecast_notice_clock_day_question import command
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_advance_commitment import STATUS
from clicomap.reporting.forecast_notice_cash_evidence import STAGES
from clicomap.reporting.forecast_notice_clock_day import checkpoint, export, labels, selected

from .forecast_policy_budget_view import _table, _won


def queue_selection(key, rows, queue, name=None):
    item = rows[st.session_state[key]]
    queue(command(item['day'], item['action'], name or item['model']))


def render(report, identity):
    from .forecast_record_selection import prepare, from_widget, remember, read
    models, action, side = selected(report)
    names = labels(report)
    preferred_side = read(identity).get('method')
    if preferred_side in names:
        side = preferred_side
    day = report['evidence_day']
    st.caption(f'{day} · 관측 {report["day_observed"]:.1f}µg/m³ · 확인 중인 변경안 {names[side]}')
    by_model = {row['model']: row for row in report['models']}
    options = tuple(by_model)
    action_options = tuple(models[0]['day_records'])
    model_col, action_col = st.columns(2)
    key = 'notice_clock_evidence_model_' + identity
    preferred = prepare(identity, 'model', key, options)
    model = model_col.selectbox('예보', options, index=options.index(preferred or models[0]['model']),
                                format_func=lambda key: by_model[key]['name'], key=key,
                                label_visibility='collapsed', on_change=from_widget, args=(identity, 'model', key)) if len(options) > 1 else options[0]
    key = 'notice_clock_evidence_action_' + identity
    preferred = prepare(identity, 'action', key, action_options)
    picked = action_col.selectbox('조치', action_options, index=action_options.index(preferred or action), format_func=RESPONSE_ACTIONS.get,
                                  label_visibility='collapsed', key=key, on_change=from_widget, args=(identity, 'action', key))
    remember(identity, model=model, action=picked, method=side)
    details = by_model[model]['day_records'][picked]
    rows = []
    for key, name in names.items():
        item = details[key]
        stage, amount = checkpoint(item)
        cash = (f'{_won(amount["required_krw"])} / {_won(amount["available_krw"])}' if amount is not None else '잔액 확인 없음')
        row = item['ledger']
        rows.append({'변경안': name, '판정': STATUS[row['status']], '추가 필요 / 가용': cash, '순집행액': _won(row['spent_krw'])})
    _table(rows, label='선택 날짜의 모의 판정과 가용액')
    stage, amount = checkpoint(details[side])
    if amount is not None:
        st.caption(f'{names[side]} · {STAGES[stage]} · 미지급 {_won(amount["unreleased_krw"])} · '
                   f'다른 예약금 {_won(amount["held_other_krw"])} · 환급 대기 {_won(amount["pending_refund_krw"])}')
    st.download_button('날짜 근거 CSV', export(report), f'notice-clock-{day}.csv', 'text/csv', on_click='ignore',
                       key='notice_clock_evidence_csv_' + identity)
