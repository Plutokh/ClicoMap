"""One-screen matched alert-rule results and a reproducible comparison export."""
import csv
from html import escape
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_policy_budget_question import COMPARE_RULE_BUDGETS
from clicomap.assistant.forecast_replay_diagnostics import MISSED_REASONS
from clicomap.assistant.forecast_replay_rule_question import BACK_RULES, CONFIRM, CONFIRM_RULES, OPTIONS, PICK, pair_label
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.planning.forecast_replay_rule_comparison import compare, matching_scenarios


def render(replay, scope, seal, context):
    from .conversation_workspace import _queue

    identity = seal[:12] + fingerprint(scope)[:8]
    title, back = st.columns([3, 2], vertical_alignment='center')
    title.subheader('경보 기준 비교')
    back.button('기존 결과 보기', key='rule_replay_back_'+identity, on_click=_queue, args=(BACK_RULES,), width='stretch')
    st.caption(context)
    if not scope['rules']:
        st.info(PICK)
        for i, option in enumerate(OPTIONS):
            st.button(option, key=f'rule_replay_scope_{identity}_{i}', on_click=_queue, args=(option,), width='stretch')
        return
    try:
        pairs = matching_scenarios(replay, scope['rules'])
        if not pairs:
            st.info(CONFIRM)
            st.button('같은 조건에서 두 기준 계산', key='rule_replay_confirm_'+identity, on_click=_queue,
                      args=(CONFIRM_RULES,), width='stretch')
            return
        index = st.selectbox('같은 예보와 시행안', range(len(pairs)), format_func=lambda i: pair_label(pairs[i]),
                             key='rule_replay_case_'+identity, label_visibility='collapsed') if len(pairs)>1 else 0
        pair = pairs[index]
        detail = compare(replay, pair)
    except ValueError as exc:
        st.info(str(exc))
        return
    labels = [RESPONSE_RULES[row['rule']] for row in pair]
    view = st.segmented_control('경보 기준 비교 결과', ('기간 합계', '달라진 날짜'), default='기간 합계',
                                key='rule_replay_view_'+identity, label_visibility='collapsed')
    st.caption(f'{pair[0]["days"]}일 비교 · 관측 고농도일 {pair[0]["observed_events"]}일 · '
               f'고농도일 대응 추가 {detail["gained"]}일 / 빠짐 {detail["lost"]}일 · 그중 재원 부족 {detail["cash_missed"]}일')
    if view == '달라진 날짜':
        focus = st.segmented_control('달라진 날짜 범위', ('고농도일', '전체'), default='고농도일',
                                     key='rule_replay_focus_'+identity, label_visibility='collapsed')
        rows = [{'날짜·관측': f'{row["date"]} · {row["observed"]:.1f}', labels[0]: _entry(row['before']), labels[1]: _entry(row['after'])}
                for row in detail['changes'] if focus=='전체' or row['event']]
    else:
        rows = [{'경보 기준': label, '고농도일 / 평상시': f'{row["events_served"]}일 / {row["non_events_served"]}일',
                 '가정 집행액': f'{row["spent_krw"]:,}원'} for label, row in zip(labels, pair, strict=True)]
    if rows:
        _table(rows)
    else:
        st.info('선택한 범위에서 대응이나 집행액이 달라진 날은 없습니다.')
    st.caption('같은 예보의 어느 값을 경보에 사용할지 비교했습니다. 관측 농도는 고농도일 판정에 사용합니다.')
    save, budget = st.columns(2)
    save.download_button('경보 비교 결과 저장', csv_report(pair, detail, context), 'alert-rule-comparison.csv', 'text/csv',
                         key='rule_replay_export_'+identity, on_click='ignore')
    budget.button('최소 예산 비교', key='rule_budget_link_'+identity, on_click=_queue,
                  args=(COMPARE_RULE_BUDGETS,), width='stretch')


def _status(entry):
    if entry['actions']:
        return ' · '.join(RESPONSE_ACTIONS[action] for action in entry['actions'])
    return '대응' if entry['responded'] else MISSED_REASONS[entry['reason']]


def _entry(entry):
    return f'{entry["value"]:.1f} · {_status(entry)}'


def _table(rows):
    with st.container(key='cw_replay_budget_grid'):
        st.dataframe(rows, height=138, row_height=23, hide_index=True, width='stretch')
    header = ''.join(f'<th scope="col">{escape(name)}</th>' for name in rows[0])
    body = ''.join('<tr>'+''.join(f'<td>{escape(value)}</td>' for value in row.values())+'</tr>' for row in rows)
    st.html(f'<div class="cw-tradeoff-mobile cw-replay-budget-mobile"><table aria-label="경보 기준 비교"><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>')


def csv_report(pair, detail, context):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(['비교 조건', '예보·시행안', '구분', '경보 기준', '날짜', '관측 농도', '고농도일', '사용 예측값',
                     '조치·사유', '고농도 대응일', '평상시 대응일', '가정 집행액(원)', '집행 전 총잔액(원)'])
    base = [context, pair_label(pair)]
    labels = [RESPONSE_RULES[row['rule']] for row in pair]
    for label, row in zip(labels, pair, strict=True):
        writer.writerow([*base, '기간 합계', label, '', '', '', '', '', row['events_served'], row['non_events_served'], row['spent_krw'], ''])
    for row in detail['changes']:
        for key, label in zip(('before', 'after'), labels, strict=True):
            item = row[key]
            writer.writerow([*base, '달라진 날짜', label, row['date'], row['observed'], row['event'], item['value'],
                             _status(item), '', '', item['spent'], item['before']])
    return buffer.getvalue().encode('utf-8-sig')
