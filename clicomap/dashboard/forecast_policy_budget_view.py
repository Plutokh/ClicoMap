"""Show the exact budget required by the selected response goals."""
import csv
from html import escape
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_policy_budget_question import BACK, CONFIRM_LAST, resolve
from clicomap.assistant.forecast_policy_choice_question import CONFIRM_METHODS
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_decision import RESPONSE_RULES


def render(replay, scope, seal, context):
    from .conversation_workspace import _queue

    identity = seal[:12] + fingerprint(scope)[:8]
    heading, link = st.columns([3, 2], vertical_alignment='center')
    heading.subheader('목표를 충족하는 최소 예산')
    link.button('기존 일정 보기', key='replay_budget_back_' + identity, on_click=_queue, args=(BACK,), width='stretch')
    st.caption(context)
    try:
        status, value = resolve(replay, scope)
        if status == 'rule':
            rule = st.selectbox('비교할 경보 기준', replay['request']['rules'], format_func=RESPONSE_RULES.get,
                                index=None, key='replay_budget_rule_' + identity, placeholder='경보 기준 선택')
            if rule is not None:
                status, value = resolve(replay, scope, rule=rule)
    except ValueError as exc:
        st.info(str(exc))
        return
    if status != 'result':
        st.info(value)
        if status in ('payment', 'methods'):
            text = CONFIRM_LAST if status == 'payment' else CONFIRM_METHODS
            label = '마지막 지급액만 조정' if status == 'payment' else '연결된 예보 모두로 계산'
            st.button(label, key='replay_budget_confirm_' + identity, on_click=_queue, args=(text,), width='stretch')
        return
    result = value
    qualifier = f' · 기준 밖 {result["max_ordinary"]}일 이하' if result['max_ordinary'] is not None else ''
    st.caption(f'고농도일 {result["target"]}일 이상{qualifier} · 예보 {len(result["methods"])}개 · 검토 {result["lower"]:,}–{result["upper"]:,}원')
    if result['final_payment']:
        st.caption(f'마지막 지급일 {result["final_payment"]}의 금액만 바꿨습니다. 해당 지급을 생략하는 경우도 포함합니다.')
    display = st.segmented_control('최소 예산 결과', ('시행안 비교', '가능 예산', '예보별 집행'), default='시행안 비교',
                                   key='replay_budget_display_' + identity, label_visibility='collapsed')
    if display in ('가능 예산', '예보별 집행'):
        viable = [row for row in result['rows'] if row['first_budget'] is not None]
        if not viable:
            st.info('목표를 모두 충족한 시행안이 없습니다.')
            return
        selected = st.selectbox('시행안 선택', viable, format_func=lambda row: row['plan'],
                                key='replay_budget_plan_' + identity, label_visibility='collapsed')
        if display == '가능 예산':
            rows = [{'최소 예산': _won(start), '최대 예산': _won(end)} for start, end in selected['intervals']]
        else:
            rows = [{'예보': method, '고농도일': f'{value.events}일', '기준 밖': f'{value.ordinary}일', '가정 집행액': _won(value.spent)}
                    for method, value in selected['by_method'].items()]
    else:
        rows = []
        for row in result['rows']:
            first = row['first_budget']
            support = (f'{_won(first)}부터 {row["first_range_end"]:,}원까지 · {len(row["intervals"])}구간'
                       if first is not None else f'상한에서 고농도일 최소 {row["worst_events_at_cap"]}일 · 기준 밖 최대 {row["worst_ordinary_at_cap"]}일')
            rows.append({'시행안': row['plan'], '최소 총예산': _won(first), '목표 충족 구간': support})
    _table(rows)
    st.caption('고농도일은 과거 관측으로 판정했습니다. 집행액은 가정 단가와 날짜순 시행의 계산값입니다.')
    st.download_button('최소 예산 결과 저장', csv_report(result, f'{context} · {RESPONSE_RULES[result["rule"]]}'), 'minimum-response-budget.csv', 'text/csv',
                       key='replay_budget_export_' + identity, on_click='ignore')


def _won(value):
    return '충족 안 됨' if value is None else f'{value:,}원'


def _table(rows):
    with st.container(key='cw_replay_budget_grid'):
        st.dataframe(rows, height=142, row_height=23, hide_index=True, width='stretch')
    headers = ''.join(f'<th scope="col">{escape(label)}</th>' for label in rows[0])
    body = ''.join('<tr>' + ''.join(f'<td>{escape(str(value))}</td>' for value in row.values()) + '</tr>' for row in rows)
    st.html(f'<div class="cw-tradeoff-mobile cw-replay-budget-mobile"><table aria-label="최소 예산 비교"><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></div>')


def csv_report(result, context):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(['비교 조건', '최소 고농도 대응일', '최대 기준 밖 대응일', '검토 하한(원)', '검토 상한(원)',
                     '금액을 바꾼 지급일', '구분', '시행안', '예산 시작(원)', '예산 끝(원)', '예보',
                     '고농도 대응일', '기준 밖 대응일', '가정 집행액(원)'])
    condition = [context, result['target'], result['max_ordinary'], result['lower'], result['upper'], result['final_payment']]
    for row in result['rows']:
        plan = row['plan']
        if not row['intervals']:
            writer.writerow([*condition, '목표 미충족 · 상한에서의 범위', plan, result['upper'], result['upper'], '',
                             row['worst_events_at_cap'], row['worst_ordinary_at_cap'], ''])
        for start, end in row['intervals']:
            writer.writerow([*condition, '목표 충족 구간', plan, start, end, '', '', '', ''])
        for method, outcome in row['by_method'].items():
            budget = row['first_budget']
            writer.writerow([*condition, '최소 예산에서의 가상 집행', plan, budget, budget, method,
                             outcome.events, outcome.ordinary, outcome.spent])
    return buffer.getvalue().encode('utf-8-sig')
