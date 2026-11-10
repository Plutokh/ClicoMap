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
    st.caption(case['implementation'])
    rows = case['series']
    series = st.selectbox('공표 지표', list(rows)) if len(rows) > 1 else next(iter(rows))
    chart = go.Figure(go.Bar(x=case['periods'], y=rows[series], name=series))
    chart.update_layout(height=155, xaxis_type='category', yaxis_title=case['unit'], margin=dict(l=4, r=4, t=4, b=4))
    st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_policy_process_case_chart', config={'displayModeBar': False})
    st.caption(case['evidence'])
    st.caption(case['role'])
    st.link_button('공식 자료 열기', case['source'])
