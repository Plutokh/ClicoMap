"""Show the measurements, computed summaries and study design in one result."""
import streamlit as st

from clicomap.reporting.road_cleaning_study import GROUPS, PAIRS, validate_result
from .theme import style_fig


def _chart(rows):
    import plotly.graph_objects as go

    before, after = '청소 전 (µg/m³)', '청소 후 (µg/m³)'
    figure = go.Figure()
    if len(rows) == 1:
        figure.add_scatter(x=['청소 시작 10~30분 전', '청소 종료 30~60분 후'],
                           y=[rows[0][before], rows[0][after]], mode='markers+lines', name=rows[0]['도로'])
        figure.update_yaxes(title='재비산 PM10 (µg/m³)', rangemode='tozero')
    else:
        bound = max(max(row[before], row[after]) for row in rows)
        figure.add_scatter(x=[0, bound], y=[0, bound], name='전후 동일', mode='lines', line=dict(dash='dot', color='#64748b'))
        for vehicle in dict.fromkeys(row['청소차'] for row in rows):
            selected = [row for row in rows if row['청소차'] == vehicle]
            figure.add_scatter(x=[row[before] for row in selected], y=[row[after] for row in selected],
                               text=[f"{row['시도']} {row['시군구']} {row['도로']} · {row['측정일']}" for row in selected],
                               mode='markers', name=vehicle, hovertemplate='%{text}<br>전 %{x} · 후 %{y} µg/m³<extra></extra>')
        figure.update_xaxes(title=before, rangemode='tozero')
        figure.update_yaxes(title=after, rangemode='tozero')
    figure.update_layout(height=202, margin=dict(l=6, r=8, t=6, b=5), legend=dict(orientation='h'))
    st.plotly_chart(style_fig(figure), width='stretch', theme=None, config={'displayModeBar': False})


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.caption(result['summary'])
    pairs, details, calculation, basis = st.tabs(['전후 측정', '도로별 표', '감소율 계산', '출처·해석 범위'])
    rows = result['tables'][PAIRS]
    with pairs:
        _chart(rows)
    with details:
        st.dataframe(rows, hide_index=True, width='stretch', height=126)
    with calculation:
        st.caption(result['document']['method'])
        st.dataframe(result['tables'][GROUPS], hide_index=True, width='stretch', height=142)
    with basis:
        for rule in result['limitations']:
            st.caption(rule)
        for source in result['document']['source_snapshot']['sources']:
            st.link_button(source['title'], source['url'])
