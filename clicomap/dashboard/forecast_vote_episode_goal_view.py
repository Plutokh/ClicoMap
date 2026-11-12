"""Show the feasible amounts for the episode outcome requested in chat."""
import csv
from io import StringIO

import streamlit as st

from clicomap.assistant.forecast_vote_episode_goal_question import BACK, common_summary
from clicomap.reporting.forecast_episode_response import MEASURES
from clicomap.reporting.forecast_vote_budget import outcome_at_budget

from .forecast_policy_budget_view import _table, _won


def goal_csv(report, context):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['비교 조건', '목표 유형', '최소 대응', '관측 건수', '평상시 최대 대응일', '검토 하한(원)',
                     '검토 상한(원)', '조정 지급일', '방식', '충족 하한(원)', '충족 상한(원)', '대응 횟수',
                     '평상시 대응일', '모의 집행액(원)', '판정'])
    common = [context, MEASURES[report['measure']], report['target'], report['observed'], report['max_ordinary'],
              report['lower'], report['upper'], report['final_payment']]
    for case in report['cases'].values():
        if not case['intervals']:
            writer.writerow([*common, case['label'], None, None, None, None, None, '목표 미충족'])
        for low, high in case['intervals']:
            point = outcome_at_budget(case, low)
            writer.writerow([*common, case['label'], low, high, point.episodes, point.ordinary, point.spent, '충족'])
    for low, high in report['common_intervals']:
        writer.writerow([*common, '두 방식 공통', low, high, None, None, None, '두 방식 충족'])
    return stream.getvalue().encode('utf-8-sig')


def render(report, context, identity):
    from .conversation_workspace import _queue

    name = MEASURES[report['measure']]
    ordinary = report['max_ordinary']
    unit = '일' if report['measure'] == 'continued' else '건'
    st.caption(f'관측 {report["observed"]}{unit} 중 {name} {report["target"]}회 이상' +
               (f' · 평상시 대응 {ordinary}일 이하' if ordinary is not None else ''))
    rows = []
    for case in report['cases'].values():
        intervals = case['intervals']
        cost = _won(intervals[0][0]) if intervals else '목표 미충족'
        if intervals:
            low, high = intervals[0]
            evidence = _won(low) if low == high else f'{_won(low)}~{_won(high)}'
            if len(intervals) > 1:
                evidence += f' 외 {len(intervals)-1}개'
        elif case['best'] is not None:
            amount, point = case['best']
            evidence = f'{_won(amount)}에서 최대 {point.episodes}회'
        else:
            evidence = '평상시 대응 조건 충족 금액 없음'
        rows.append({'방식': case['label'], '최소 총예산': cost, '충족 구간 또는 최대 대응': evidence})
    _table(rows, label='고농도 흐름 목표의 최소 예산')
    st.caption(common_summary(report))
    st.caption(f'검토 범위 {_won(report["lower"])}~{_won(report["upper"])} · 보관 예보와 과거 관측을 이용한 모의 대응입니다.')
    if report['final_payment']:
        st.caption(f'{report["final_payment"]} 마지막 공통 지급액만 조정했습니다.')
    save, back = st.columns(2)
    save.download_button('목표 예산 CSV', goal_csv(report, context), 'forecast-episode-goal-budgets.csv',
                         'text/csv', key='vote_episode_goal_csv_'+identity, on_click='ignore', width='stretch')
    back.button('이전 결과 보기', key='vote_episode_goal_back_'+identity, on_click=_queue, args=(BACK,), width='stretch')
