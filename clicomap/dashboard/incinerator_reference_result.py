"""Open the selected historic evidence from the answer workspace."""
import streamlit as st

from clicomap.reporting.incinerator_reference import validate_result
from .policy_process_cases import load, render_case


def render(result):
    validate_result(result)
    st.subheader(result['title'])
    st.caption(result['summary'])
    fields = result['adapter_request']['fields']
    daily = fields.get('daily')
    annual = fields.get('annual')
    if result['document']['case_ids'] == ['cheongju_incinerator_days']:
        from .cheongju_incinerator_case import render as render_daily

        render_daily(daily, annual=annual, show_summary=False)
        return
    values, history = st.tabs(['요청 연도 자료', '전체 사례와 시계열'])
    with values:
        tables = result['tables']
        focus = fields.get('focus')
        labels = {'contracts': '영월 교체·정비 계약금과 지급액', 'operating': '양평군 소각시설 운영·증설 결산',
                  'observations': '양평 배출구 1번 연간 공표 평균', 'monthly_nox': '양평 질소산화물 연간 공표값'}
        selected_table = labels.get(focus)
        if selected_table in tables:
            st.dataframe(tables[selected_table], hide_index=True, width='stretch', height=157)
        elif result['metrics']:
            st.dataframe([dict(항목=row['label'], 값=row['value'], 단위=row['unit'], 근거=row['basis'])
                          for row in result['metrics']], hide_index=True, width='stretch', height=157)
        with st.popover('다른 공개 표 보기'):
            for label, rows in tables.items():
                with st.expander(label):
                    st.dataframe(rows, hide_index=True, width='stretch')
    with history:
        catalog = {case['id']: case for case in load()}
        cases = [catalog[case_id] for case_id in result['document']['case_ids']]
        selected = cases[0] if len(cases) == 1 else st.selectbox(
            '시설 선택', cases, format_func=lambda case: case['name'], key='cw_incinerator_site')
        render_case(selected, daily=daily, annual=annual)
