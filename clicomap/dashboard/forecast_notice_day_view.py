"""Display a selected notice candidate's archived and financial evidence."""
import streamlit as st

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.reporting.forecast_advance_commitment import STATUS

from .forecast_notice_model_date_view import export
from .forecast_policy_budget_view import _table, _won


def case_label(case):
    dates = ' / '.join(case['dates'])
    return f'{case["index"]}번 · {dates} · {"목표 충족" if case["feasible"] else "목표 미충족"}'


def _choose(value, identity, queue):
    st.info(value['prompt'])
    if cases := value.get('candidates'):
        rows = {case['index']: case for case in sorted(cases, key=lambda case: (not case['feasible'], case['index']))}
        selected = st.selectbox('공지일 후보', tuple(rows), format_func=lambda index: case_label(rows[index]),
                                label_visibility='collapsed', key='notice_day_case_' + identity)
        label, command = '이 후보 선택', f'후보 {selected}번'
    elif days := value.get('choices'):
        selected = st.selectbox('시행일', days, label_visibility='collapsed', key='notice_day_date_' + identity)
        label, command = '이 날짜 선택', selected
    else:
        return
    st.button(label, on_click=queue, args=(command,), key='notice_day_choose_' + identity)


def _cash_row(item):
    row = item['ledger']
    if row['refund_krw']:
        refund = f'{_won(row["refund_krw"])} · {row["refund_credit_day"]}'
        if row['refund_credited_krw'] < row['refund_krw']:
            refund += ' 예정'
    else:
        refund = '없음'
    return {'예보': item['model_label'], '예약금': _won(row['hold_krw']), '환급': refund,
            '순집행액': _won(row['spent_krw'])}


def _signal_row(item):
    row = item['ledger']
    if row['status'] in ('notice_cancelled', 'notice_avoided'):
        notice = row.get('cancelled_on') or row['notice_day']
        status = f'{STATUS[row["status"]]} · {notice}'
    else:
        status = STATUS[row['status']]
    balance = row.get('decision_available_krw')
    signal = f'{item["signal"]:.1f}'
    if item['recheck'] is not None:
        signal += f' → {item["recheck"]:.1f}'
    return {'예보': item['model_label'], '예보값(µg/m³)': signal, '판정': status,
            '확정 전 가용액': '확정 전 종료' if balance is None else _won(balance)}


def render(value, budget, identity, queue):
    if 'case' in value:
        st.caption(case_label(value['case']))
    if 'prompt' in value:
        _choose(value, identity, queue)
        return
    day = value['day']
    event = '기준일' if value['high'] else '기준 밖'
    st.caption(f'{day} 관측 {value["observed"]:.1f}µg/m³ ({event})')
    choices = value['evidence']
    keys = tuple(choices)
    from clicomap.reporting.forecast_notice_cash_evidence import preferred
    from .forecast_notice_cash_view import render as render_cash
    from .forecast_record_selection import from_widget, prepare, remember

    default = preferred(choices, value.get('action')) if value.get('cash') else next((key for key in keys if any(
        row['ledger']['status'] == 'notice_cancelled'
                   for row in choices[key]['models'])), keys[0])
    options = [key[1] for key in keys]
    widget_key = 'notice_day_action_' + identity
    selected = prepare(identity, 'action', widget_key, options)
    action = st.segmented_control('조치', options, default=selected or default[1],
                                  format_func=RESPONSE_ACTIONS.get, label_visibility='collapsed',
                                  key=widget_key, on_change=from_widget,
                                  args=(identity, 'action', widget_key)) or default[1]
    remember(identity, action=action)
    group = choices[day, action]
    sample = group['models'][0]['ledger']
    st.caption(f'{group["trigger"]} · {RESPONSE_RULES[group["field"]]} · 확정일 {sample["decision_day"]} · 사용 관측 {sample["as_of"]}')
    from .forecast_record_selection import panel as select_panel

    panel = select_panel(identity, '당일 근거 보기', ('예보·판정', '예약·환급', '예산 흐름'),
                         '예산 흐름' if value.get('cash') else '예보·판정', 'notice_day_panel_' + identity)
    if panel == '예산 흐름':
        render_cash(value, group, action, budget, identity)
        return
    cash = panel == '예약·환급'
    _table([(_cash_row if cash else _signal_row)(item) for item in group['models']],
           label='공지 후보의 예약·환급 근거' if cash else '공지 후보의 예보·판정 근거')
    st.download_button('당일 근거 CSV', export((day, action), group, case=value['case']['index'], budget=budget),
                       f'notice-{value["case"]["index"]}-{day}-{action}.csv', 'text/csv',
                       on_click='ignore', key='notice_day_csv_' + identity)
