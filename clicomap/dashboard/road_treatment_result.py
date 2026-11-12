"""Compact comparison and day-level road application trace."""
import streamlit as st

from clicomap.reporting.road_treatment import validate_result
from .road_dust_observations import render as render_observations
from .theme import style_fig


def _coverage_chart(rows):
    import plotly.graph_objects as go

    figure = go.Figure()
    for label, color in (('A안', '#3971bb'), ('B안', '#ab641c')):
        days = [row for row in rows if row['대안'] == label and '유효 거리 하한(km)' in row]
        if not days:
            continue
        lower = [row['유효 거리 하한(km)'] for row in days]
        upper = [row['유효 거리 상한(km)'] for row in days]
        x = [row['일차'] for row in days]
        if lower != upper:
            figure.add_scatter(x=x, y=lower, name=label+' 하한', line=dict(color=color, shape='hv', dash='dot'))
        figure.add_scatter(x=x, y=upper, name=label if lower == upper else label+' 상한', line=dict(color=color, shape='hv'))
    if figure.data:
        figure.update_layout(height=176, margin=dict(l=6,r=8,t=6,b=5), xaxis_title='시행 일차',
                             yaxis_title='유효 도로(km)', legend=dict(orientation='h'), yaxis_rangemode='tozero')
        st.plotly_chart(style_fig(figure), width='stretch', theme=None, config={'displayModeBar': False})


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.caption(result['summary'])
    overview, timeline, observations, sources = st.tabs(['대안 비교', '일차별 계산', '공개 관측', '근거와 가정'])
    with overview:
        st.dataframe(result['tables']['대안별 작업과 효과'], hide_index=True, width='stretch', height=108)
        st.caption('유효 거리·일은 각 일차에 효과가 적용되는 도로 길이를 더한 값입니다.')
    with timeline:
        rows = result['tables']['일차별 살포·유효 거리']
        if rows:
            _coverage_chart(rows)
            st.dataframe(rows, hide_index=True, width='stretch', height=156)
        else:
            st.caption('시행일을 알려주면 살포 거리, 유효 거리와 비용을 일차별로 표시합니다. 예를 들어 “A안 일정: 1일차, 2일차, 3일차”입니다.')
    with observations:
        render_observations(result['adapter_request']['fields'].get('region'))
    with sources:
        st.caption(result['document']['method'])
        for note in result['limitations']:
            st.caption(note)
        for source in result['document']['source_snapshot']['sources']:
            st.link_button(source['title'], source['url'])
