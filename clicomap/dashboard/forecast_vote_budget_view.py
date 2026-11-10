"""Present agreement budget intervals and exact same-amount results."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_operation_question import EPISODES
from clicomap.assistant.forecast_vote_budget_question import OPEN, RETURN
from clicomap.assistant.forecast_vote_trace_question import OPEN as TRACE_OPEN
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.reporting.forecast_vote_budget import AGREEMENT, agreement_label, outcome_at_budget, outcome_status

from .forecast_policy_budget_view import _short_method, _table, _won


SAME = '같은 금액으로 비교해줘'


def _budget_range(low, high):
    return _won(low) if low == high else f'{_won(low)}~{_won(high)}'


def budget_csv(value, context):
    vote, comparison, amount = value['vote'], value['comparison'], value['amount']
    target, ordinary = comparison['target'], comparison['max_ordinary']
    fixed = ' · '.join(f'{row["date"]} {RESPONSE_ACTIONS.get(row["account"], "공통")} {row["amount_krw"]}원'
                       for row in comparison['fixed_releases'])
    reserved = ' · '.join(f'{key} {value}원' for key, value in comparison['reserved'].items())
    common = [context, vote['plan'], RESPONSE_RULES[vote['rule']], agreement_label(vote), comparison['lower'],
              comparison['upper'], fixed, reserved, comparison['final_payment'], target, ordinary, amount]
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['비교 조건', '시행안', '경보 기준', '합의 조건', '검토 하한(원)', '검토 상한(원)', '고정 지급', '고정 전용액',
                     '조정 지급일', '고농도 최소 대응일', '평상시 최대 대응일', '같은 예산(원)', '예보 방식',
                     '충족 구간 하한(원)', '충족 구간 상한(원)', '고농도 대응일', '평상시 대응일', '가정 집행액(원)', '판정'])
    for method in comparison['methods'].values():
        if amount is not None:
            point = outcome_at_budget(method, amount)
            writer.writerow([*common, method['label'], None, None, point.events, point.ordinary, point.spent,
                             outcome_status(point, target, ordinary)])
            continue
        if not method['intervals']:
            writer.writerow([*common, method['label'], None, None, None, None, None, '검토 범위에서 미충족'])
        for low, high in method['intervals']:
            point = outcome_at_budget(method, low)
            writer.writerow([*common, method['label'], low, high, point.events, point.ordinary, point.spent, '충족'])
    return stream.getvalue().encode('utf-8-sig')


def render_budget(value, reference, context, identity):
    from .conversation_workspace import _queue

    if value.get('trace'):
        from .forecast_vote_budget_trace_view import render_trace
        render_trace(value['trace'], context, identity)
        return
    comparison = value['comparison']
    target, ordinary = comparison['target'], comparison['max_ordinary']
    amount = value['amount']
    if target is not None:
        goal = f'고농도일 {target}일 이상' + (f' · 평상시 {ordinary}일 이하' if ordinary is not None else '')
        st.caption(goal)
    methods = comparison['methods']
    pairs = [(methods[AGREEMENT]['label'], methods[AGREEMENT]),
             (_short_method(methods[reference]['label']), methods[reference])]
    rows = []
    if amount is None:
        for label, method in pairs:
            intervals = method['intervals']
            row = {'방식': label, '최소 총예산': _won(intervals[0][0]) if intervals else '목표 미충족'}
            row['첫 충족 구간'] = _budget_range(*intervals[0]) if intervals else '범위 내 없음'
            if len(intervals) > 1:
                row['첫 충족 구간'] += f' 외 {len(intervals) - 1}개'
            rows.append(row)
        _table(rows, label='합의와 단독 예보의 최소 예산')
        st.caption(f'검토 범위 {_budget_range(comparison["lower"], comparison["upper"])} · 전체 충족 구간은 CSV에 있습니다.')
    else:
        for label, method in pairs:
            point = outcome_at_budget(method, amount)
            row = {'방식': label, '고농도 / 평상시': f'{point.events}일 / {point.ordinary}일',
                   '가정 집행액': _won(point.spent)}
            if target is not None:
                row['판정'] = outcome_status(point, target, ordinary)
            rows.append(row)
        _table(rows, label='합의와 단독 예보의 동일 예산')
        st.caption(f'같은 예산 {_won(amount)} · 저장된 발동 기준과 운영일을 적용했습니다.')
    if comparison['final_payment']:
        st.caption(f'{comparison["final_payment"]} 공통 지급액만 조정 · 고정액 {_won(comparison["lower"])}')
    elif comparison['reserved']:
        st.caption(f'전용 재원 {_won(comparison["lower"])} 고정 · 공통 예산만 조정')
    save, next_view = st.columns(2)
    save.download_button('예산 결과 저장', budget_csv(value, context), 'forecast-vote-budgets.csv',
                         'text/csv', key='vote_budget_export_' + identity, on_click='ignore', width='stretch')
    if amount is None:
        next_view.button('같은 금액 비교', key='vote_budget_fixed_' + identity, on_click=_queue, args=(SAME,), width='stretch')
    else:
        next_view.button('최소 예산 비교', key='vote_budget_min_' + identity, on_click=_queue, args=(OPEN,), width='stretch')
    trace, episodes, back = st.columns(3)
    trace.button('날짜별 차이', key='vote_budget_trace_open_' + identity, on_click=_queue, args=(TRACE_OPEN,), width='stretch')
    episodes.button('고농도 흐름', key='vote_budget_episodes_' + identity, on_click=_queue, args=(EPISODES,), width='stretch')
    back.button('대응·비용 보기', key='vote_budget_back_' + identity, on_click=_queue, args=(RETURN,), width='stretch')
