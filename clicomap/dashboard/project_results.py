"""Mass and deployment timelines for dedicated long/short planning screens."""
import pandas as pd
import plotly.express as px
import streamlit as st
from clicomap.scenarios.regional import PolicyScenario
from clicomap.scenarios.policy_schedule import deployment_fraction
from . import theme


def render(calculation, *, stale):
    draft = calculation['input']
    annual = draft['project_kind'] == 'long_term'
    frame = pd.DataFrame(calculation['series'])
    local = frame.loc[frame.region.eq(draft['region'])].copy()
    st.subheader('연도별·누적 감축량' if annual else '시행일별 감축량')
    for row in calculation['records']:
        if row['region'] == draft['region']:
            st.caption(f'{row["plan"]}안 · 평가 {row["evaluated_days"]:,}일 / 선택 지역 시행 {row["scheduled_days"]:,}일 / 감축률 양수 {row["active_days"]:,}일')
    chart = px.bar(local, x='period', y='reduction_tonnes', color='plan', barmode='group',
                   labels={'period': '연도' if annual else '날짜', 'reduction_tonnes': f'{draft["pollutant"]} 감축량 (t)', 'plan': '대안'})
    chart.update_xaxes(type='category')
    st.plotly_chart(theme.style_fig(chart), width='stretch')
    st.caption('감축량 = 기준 − 대안. 양수는 감소, 음수는 증가입니다. 연간 자료를 균등 배분한 추정이며 실제 실적이 아닙니다.')
    if annual:
        local['cumulative_reduction_tonnes'] = local.groupby('plan').reduction_tonnes.transform(lambda v: v.cumsum(skipna=False))
        curve = px.line(local, x='period', y='cumulative_reduction_tonnes', color='plan', markers=True,
                        labels={'period': '연도', 'cumulative_reduction_tonnes': '누적 감축량 (t)', 'plan': '대안'})
        curve.update_xaxes(type='category')
        st.plotly_chart(theme.style_fig(curve), width='stretch')
        deployment = []
        for plan in ('A', 'B') if draft['b_enabled'] else ('A',):
            for i, spec in enumerate(draft['plans'][plan], 1):
                if draft['region'] not in spec['targets'] or spec['policy_type'] != 'ev_transition':
                    continue
                policy = PolicyScenario(**spec)
                for year in range(draft['year'], draft['end_year'] + 1):
                    deployment.append({'대안·대책': f'{plan}안 #{i}', '연도': str(year),
                                       '연말 대체 비율 (%)': policy.reduction_pct * deployment_fraction(policy, f'{year}-12-31')})
        if deployment:
            st.dataframe(pd.DataFrame(deployment), hide_index=True, width='stretch')
            st.caption('각 대책의 대상 차량군 안에서의 연말 대체 비율입니다. 여러 대책의 비율을 더하지 않습니다.')
    display = local.rename(columns={'period': '연도' if annual else '날짜', 'plan': '대안',
        'reference_emission_tonnes': '기준 배출량 (t)', 'scenario_emission_tonnes': '대안 배출량 (t)',
        'reduction_tonnes': '감축량 (t)', 'active_days': '효과 적용 일수'})
    cols = ['연도' if annual else '날짜', '대안', '기준 배출량 (t)', '대안 배출량 (t)', '감축량 (t)', '효과 적용 일수']
    st.dataframe(display[cols], hide_index=True, width='stretch')
    st.download_button('시계열 CSV 내려받기', local.to_csv(index=False).encode('utf-8-sig'),
                       'clicomap-project-timeseries.csv', 'text/csv', disabled=stale, key='pw_series_csv')
