"""Trace the reported installation cost and the scenario's operating-year effect."""
import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.industrial_installation import LABELS, validate_result
from .theme import style_fig


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.caption(result['summary'])
    timeline = result['tables']['가동연차별 참고 감축']
    trace, costs, evidence = st.tabs(['감축 과정', '설치 실적', '사용한 근거'])
    with trace:
        if timeline:
            st.caption('총설치비 → 연간 가동시간 → 사용연수에 따른 누적 배출 감축')
            chart = go.Figure()
            for species in dict.fromkeys(row['물질'] for row in timeline):
                rows = [row for row in timeline if row['물질'] == species]
                chart.add_scatter(x=[row['가동후_연차'] for row in rows], y=[row['누적참고감축_t'] for row in rows],
                                  name=LABELS[species], mode='lines+markers')
            chart.update_layout(height=180, xaxis_title='가동 시작 후 (년)', yaxis_title='누적 참고 감축 (t)',
                                margin=dict(l=4, r=6, b=8, t=6))
            st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_industry_ref_timeline',
                            config={'displayModeBar': False})
        if result['rows']:
            st.dataframe(result['rows'], hide_index=True, width='stretch',
                         column_config={'수명기간_톤_총설치비10억원당': '수명기간 감축 (t/총설치비 10억원)'})
        if missing := result['document']['missing']:
            st.caption('추가 측정자료가 필요한 물질 · '+', '.join(missing))
    with costs:
        for column, row in zip(st.columns(3), result['metrics'][:3], strict=True):
            column.metric(row['label'], f"{row['value']:,}{row['unit']}", help=row['basis'])
        st.caption('방지시설과 IoT의 2021~2023년 실제 설치비입니다. 공공지원과 민간 자부담을 포함합니다.')
    with evidence:
        st.dataframe([dict(항목=row['label'], 값=str(row['value']), 단위=row['unit'], 근거=row['basis'])
                      for row in result['inputs']], height=175, hide_index=True, width='stretch')
        for limitation in result['limitations']:
            st.caption(limitation)
        st.link_button('한국환경연구원 원문 · 표 4-11~4-14', result['document']['source'])
