"""Present observed air separately from missing policy comparisons."""

import streamlit as st
import plotly.graph_objects as go

from clicomap.reporting.sasang_road_review import ASSUMPTIONS, HISTORY, OBSERVATIONS, OPERATIONS, PM, validate_result


VISIBLE_COLUMNS = {
    OBSERVATIONS: ('날짜', '두 지점 관측 평균 (µg/m³)', '정책 적용·미적용 예측',
                   '청소 작업 표본', '학장동 (µg/m³)', '덕포동 (µg/m³)'),
    HISTORY: ('항목', '대조', '현재', '비교할 기록'),
}


def plot(doc, key):
    graph = go.Figure()
    x = [row['date'] for row in doc['days']]
    for pollutant, label in PM.items():
        graph.add_scatter(name=label, x=x, y=[row['pairs'][pollutant] for row in doc['days']], mode='lines+markers',
                          connectgaps=False, hovertemplate='%{x|%m/%d} · %{y:.2f} µg/m³<extra>%{fullData.name}</extra>')
    graph.update_layout(height=190, margin=dict(l=3, r=3, t=6, b=2), yaxis_title='µg/m³',
                        legend=dict(orientation='h', y=1, yanchor='bottom'))
    graph.update_xaxes(tickformat='%m/%d')
    st.plotly_chart(graph, key=key, config={'displayModeBar': False}, width='stretch')


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.write(result['summary'])
    doc = result['document']
    tabs = [OBSERVATIONS, ASSUMPTIONS, OPERATIONS, HISTORY]
    for tab, name in zip(st.tabs(tabs, default=doc['primary'], key='sasang_road_'+result['seal'][:12]), tabs, strict=True):
        with tab:
            rows = result['tables'][name]
            if rows:
                st.dataframe(rows, hide_index=True, width='stretch', height=min(54 + 28*len(rows), 224), row_height=28,
                             column_order=VISIBLE_COLUMNS.get(name))
            elif name == OPERATIONS:
                st.caption('조회 기간에 사상구와 연결할 수 있는 작업 표본이 없습니다.')
            if name == OBSERVATIONS and len(doc['days']) > 1:
                with st.expander('일별 관측 그래프'):
                    plot(doc, 'sasang_road_analysis_plot')
            if name == ASSUMPTIONS:
                st.caption('작업 표본의 노선과 대기 관측을 같은 날짜 기준으로 대조했습니다. 정책 적용·미적용 비교에는 별도의 자료가 필요합니다.')
