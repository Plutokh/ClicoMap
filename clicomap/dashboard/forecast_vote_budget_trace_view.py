"""Show the observed dates and action balances behind a budget change."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_replay_diagnostics import MISSED_REASONS
from clicomap.assistant.forecast_vote_trace_question import BACK
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_vote_budget_trace import financial_losses

from .forecast_policy_budget_view import _table, _won


_REASONS = {**MISSED_REASONS, 'responded': '대응', 'priority': '조치 우선순위'}


def trace_csv(trace, context):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(['비교 조건', '방식', '이전 예산(원)', '비교 예산(원)', '조정 지급일', '고정액(원)', '날짜',
                     '관측 PM2.5', '고농도일', '조치', '이전 판정', '비교 판정', '조치비(원)',
                     '이전 조치 집행 가능액(원)', '비교 조치 집행 가능액(원)', '이전 조치 공통 사용 가능액(원)',
                     '비교 조치 공통 사용 가능액(원)', '이전 조치 전용 잔액(원)', '비교 조치 전용 잔액(원)',
                     '이전 당일 지급액(원)', '비교 당일 지급액(원)', '이전 당일 집행액(원)', '비교 당일 집행액(원)',
                     '앞선 누적 집행액 차이(원)', '발동 기준 충족 예보 수'])
    shared = [context, trace['label'], *trace['amounts'], trace['final_payment'], trace['fixed']]
    for row in trace['rows']:
        old, new = row['before'], row['after']
        for action in trace['actions']:
            a, b = (entry['action_cash'].get(action, {}) for entry in (old, new))
            writer.writerow([*shared, row['date'], row['observed'], '예' if row['event'] else '아니요',
                RESPONSE_ACTIONS[action], _REASONS[old['actions'][action]], _REASONS[new['actions'][action]],
                a.get('cost_krw', b.get('cost_krw')), a.get('available_krw'), b.get('available_krw'),
                a.get('shared_krw'), b.get('shared_krw'), a.get('dedicated_krw'), b.get('dedicated_krw'),
                old.get('released_today_krw'), new.get('released_today_krw'), old['spent_krw'], new['spent_krw'],
                row['previous_spend_delta'], new.get('votes', {}).get(action)])
    return buffer.getvalue().encode('utf-8-sig')


def _day_label(row):
    return f'{row["date"]} · {row["observed"]:g}µg/m³'


def _spending(row):
    return f'{_won(row["before"]["spent_krw"])} → {_won(row["after"]["spent_krw"])}'


def _preview(trace):
    if losses := financial_losses(trace):
        rows = []
        earlier = losses[0][2]
        if earlier:
            label = '앞선 집행액 증가' if not earlier['event'] or earlier['old_actions'] else '고농도일 추가 대응'
            rows.append({'날짜 · 관측': _day_label(earlier), '변화': label, '집행 근거': _spending(earlier)})
        for loss, action, _ in losses[:2]:
            funds = loss['after']['action_cash'][action]
            cash = f'필요 {_won(funds["cost_krw"])} · 가능 {_won(funds["available_krw"])}'
            rows.append({'날짜 · 관측': _day_label(loss), '변화': f'{RESPONSE_ACTIONS[action]} 빠짐', '집행 근거': cash})
        return rows
    changed = sorted((row for row in trace['rows'] if row['changed']), key=lambda row: (not row['event'], row['date']))
    return [{'날짜 · 관측': _day_label(row),
             '변화': ' · '.join(RESPONSE_ACTIONS[key] for key in row['new_actions']) or '미대응',
             '집행 근거': _spending(row)} for row in changed[:2]]


def render_trace(trace, context, identity):
    from .conversation_workspace import _queue

    old, new = trace['old'], trace['new']
    first, second = trace['amounts']
    st.caption(f'{trace["label"]} · 예산 {_won(first)} → {_won(second)}')
    st.caption(f'고농도 대응 {old["events_served"]} → {new["events_served"]}일 · 추가 {len(trace["gains"])}일 · 빠짐 {len(trace["losses"])}일')
    if trace['final_payment']:
        st.caption(f'{trace["final_payment"]} 공통 지급액만 조정 · 고정액 {_won(trace["fixed"])}')
    elif trace['fixed']:
        st.caption(f'전용 재원 {_won(trace["fixed"])} 고정')
    rows = _preview(trace)
    if rows:
        _table(rows, label='예산에 따라 대응이 바뀐 날짜')
        st.caption('대표 날짜를 표시합니다. CSV에는 두 금액의 일별 조치와 집행 가능액을 모두 담았습니다.')
    else:
        st.info('두 금액에서 대응한 조치와 날짜가 같습니다.')
    save, back = st.columns(2)
    save.download_button('일별 원장 저장', trace_csv(trace, context), 'forecast-budget-date-trace.csv',
                         'text/csv', key='vote_budget_trace_' + identity, on_click='ignore', width='stretch')
    back.button('예산 결과 보기', key='vote_budget_trace_back_' + identity, on_click=_queue, args=(BACK,), width='stretch')
