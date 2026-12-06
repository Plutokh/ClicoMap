"""Show the measurements, computed summaries and study design in one result."""
from contextlib import nullcontext
import pandas as pd
import streamlit as st

from clicomap.reporting.road_cleaning_study import GROUPS, PAIRS, validate_result
from .theme import style_fig


def _chart(rows):
    import plotly.graph_objects as go

    before, after = '청소 전 (µg/m³)', '청소 후 (µg/m³)'
    figure = go.Figure()
    if len(rows) == 1:
        figure.add_scatter(x=['청소 전', '청소 후'],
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
    figure.update_xaxes(automargin=True)
    figure.update_yaxes(automargin=True)
    figure.update_layout(height=278, margin=dict(l=8, r=10, t=54, b=38),
                         legend=dict(orientation='h', x=0, y=1.03, yanchor='bottom'))
    st.plotly_chart(style_fig(figure), width='stretch', theme=None, config={'displayModeBar': False})


def render_aggregation(result, *, embedded=False):
    from .side_panel import docked
    from .policy_workbench import guide_step

    total = result['tables'][GROUPS][0]
    panel = nullcontext() if embedded else docked('평균 산출 방법', 'cw_calculation_panel')
    with panel, st.container(key='cw_result_calculation'):
        guide_step('calculation','계산 확인','두 평균이 어떤 방식으로 산출되는지 아래에서 비교하세요.',complete=True)
        st.caption(result['title'])
        st.markdown('**구간별 감소율의 평균**')
        st.write(f"각 구간에서 (청소 전 − 청소 후) ÷ 청소 전 × 100을 계산한 뒤 평균하면 **{total['구간별 감소율 평균 (%)']:g}%입니다.**")
        st.markdown('**평균 농도의 감소율**')
        st.write(f"청소 전후의 농도를 각각 평균한 뒤 (전 평균 − 후 평균) ÷ 전 평균 × 100을 계산하면 **{total['평균 농도 변화율 (%)']:g}%입니다.**")
        st.caption('청소만의 효과와 지속시간을 평가하려면 같은 시간대에 측정한 대조 구간 자료가 필요합니다.')


def render(result, *, actions=None):
    validate_result(result)
    rows = result['tables'][PAIRS]
    total = result['tables'][GROUPS][0]
    dates = sorted({row['측정일'] for row in rows})
    measured = dates[0] if len(dates)==1 else f'{dates[0]} ~ {dates[-1]}'
    st.subheader(result['title'])
    st.caption(f'공개 현장 관측 · {measured} · {len(rows)}구간')
    st.metric('도로 재비산 PM10 전후 평균',
              f"{total['전 평균 (µg/m³)']:g} → {total['후 평균 (µg/m³)']:g} µg/m³")
    st.caption('청소만의 효과를 평가하려면 같은 시간대의 대조 구간 자료가 필요합니다.')
    if actions:
        actions()
    seal = result['seal']
    tab_key = 'cw_road_result_tab_'+seal[:12]
    previous_seal, previous_tab = st.session_state.get('cw_road_selected_tab', (None, '도로별 표'))
    pairs, details, groups = st.tabs(
        ['전후 측정', '도로별 표', '청소차별 집계'], key=tab_key,
        default=previous_tab if previous_seal==seal else '도로별 표',
        on_change=lambda: st.session_state.update(cw_road_selected_tab=(seal,st.session_state[tab_key])),
    )
    with pairs:
        _chart(rows)
    _tables(result, details, groups)


def render_details(result):
    details, groups = st.tabs(['도로별 표', '청소차별 집계'])
    _tables(result, details, groups)


def _tables(result, details, groups):
    with details, st.container(key='cw_road_pairs'):
        before, after = '청소 전 (µg/m³)', '청소 후 (µg/m³)'
        table = pd.DataFrame(result['tables'][PAIRS])
        st.caption('도로 재비산 PM10 농도 (µg/m³)')
        st.table(table[['도로', '측정일', before, after]].set_index('도로').rename(
            columns={before:'청소 전', after:'청소 후'}))
        with st.expander('구간·청소차 세부정보'):
            st.dataframe(table.drop(columns=[before, after]), hide_index=True, width='stretch')
    with groups:
        st.dataframe(result['tables'][GROUPS], hide_index=True, width='stretch', height=142)
