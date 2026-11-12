"""Official case summaries for inspecting the boundary of model validation."""
import json
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from .theme import style_fig


DATA = Path(__file__).resolve().parents[1]/'data/static/policy_process_cases.json'


@st.cache_data(show_spinner=False)
def load():
    return json.loads(DATA.read_text(encoding='utf-8'))['cases']


def render():
    cases = load()
    case = st.selectbox('공개 시행 사례', cases, format_func=lambda item: item['name'])
    render_case(case)


def render_case(case, *, daily=None, annual=None):
    st.caption(case['implementation'])
    if case['id'] == 'namjeju_bio_2014':
        from .plant_process_view import render as render_plant

        render_plant()
        return
    if case['id'] == 'national_road_cleaning_2023':
        from .road_cleaning_case import render as render_road_cleaning

        render_road_cleaning(case)
        return
    if case['id'] == 'cleanroad_followups_2026':
        from .road_action_followups_view import render as render_actions

        render_actions(case)
        return
    if case['id'] == 'yeongdong_shutdown_2017':
        from .coal_shutdown_case import render as render_shutdown

        render_shutdown()
        return
    if case['id'] == 'incheon_seogu_iot_2025':
        from .incheon_iot_case import render as render_iot

        render_iot(case)
        return
    if case['id'] == 'kei_small_facility_replacements':
        from .industrial_installation_case import render as render_industry

        render_industry(case)
        return
    if case['id'] == 'yeongwol_filter_payments_2021_2024':
        from .yeongwol_filter_case import render as render_payments

        render_payments()
        return
    if case['id'] == 'yangpyeong_stack_history':
        from .yangpyeong_stack_case import render as render_stack_history

        render_stack_history()
        return
    if case['id'] == 'cheongju_incinerator_days':
        from .cheongju_incinerator_case import render_catalog

        render_catalog(daily, annual)
        return
    if case['id'] == 'seoul_green_zone':
        from .seoul_green_zone_view import render as render_daily

        display = st.segmented_control('서울 사례의 근거', ('단속일 전후 원자료', '서울시 공표 집계'),
                                       default='단속일 전후 원자료', required=True, label_visibility='collapsed')
        if display == '단속일 전후 원자료':
            render_daily()
            return
    rows = case['series']
    series = st.selectbox('공표 지표', list(rows)) if len(rows) > 1 else next(iter(rows))
    chart = go.Figure(go.Bar(x=case['periods'], y=rows[series], name=series))
    chart.update_layout(height=155, xaxis_type='category', yaxis_title=case['unit'], margin=dict(l=4, r=4, t=4, b=4))
    st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_policy_process_case_chart', config={'displayModeBar': False})
    st.caption(case['evidence'])
    st.caption(case['role'])
    st.link_button('공식 자료 열기', case['source'])
