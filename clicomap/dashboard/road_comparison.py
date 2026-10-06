"""Opt-in short-term road activity and compliance comparison widgets."""
from copy import deepcopy

import pandas as pd
import plotly.express as px
import streamlit as st

from clicomap.planning.road_comparison import defaults
from clicomap.reporting.road_comparison import break_even_text, sensitivity_csv, PREFERRED, CASES
from . import theme


def _seed(key, value):
    st.session_state.setdefault(key, deepcopy(value))


def render_inputs(draft):
    if draft.get('project_kind') != 'short_term':
        return
    with st.expander('도로이동 NOx A/B 분석 · 활동 패턴과 준수율', expanded=False):
        _seed('pw_road_enabled', 'road_comparison' in draft)
        enabled = st.checkbox('도로이동 NOx A/B 분석 사용', key='pw_road_enabled')
        if not enabled:
            draft.pop('road_comparison', None)
            st.session_state.pop('pw_road_comparison', None)
            st.caption('한 시군구·NOx·A/B 각각 차량 운행제한 1개에서 사용할 수 있습니다.')
            return
        st.caption('결과 지역의 도로이동 NOx만 비교합니다. A/B를 켜고 각 안에 같은 지역의 차량 운행제한을 하나씩 등록하세요. 기준 조치는 최대 하나입니다.')
        spec = deepcopy(draft.get('road_comparison', defaults(draft)))
        profile = spec['profile']
        _seed('pw_road_profile_mode', profile['mode'])
        profile['mode'] = st.selectbox('일별 활동 패턴', ['uniform', 'calendar'],
            format_func=lambda v: '균등 배분' if v == 'uniform' else '평일·주말·공휴일·월별 가정', key='pw_road_profile_mode')
        if profile['mode'] == 'calendar':
            st.caption('상대 활동량: 평일 1을 기준으로 주말 0.8이면 평일의 80% 활동이라는 입력 가정입니다. 아래 기본값은 실측 자료가 아닙니다.')
            for column, field, label in zip(st.columns(3), ('weekday', 'weekend', 'holiday'), ('평일 상대 활동량', '주말 상대 활동량', '공휴일 상대 활동량')):
                key = f'pw_road_{field}'
                _seed(key, float(profile[field]))
                profile[field] = column.number_input(label, min_value=0., max_value=100., step=.1, key=key)
            _seed('pw_road_holidays', '\n'.join(profile['holidays']))
            text = st.text_area('공휴일 날짜 · 한 줄에 YYYY-MM-DD', key='pw_road_holidays',
                help='평가기간이 속한 전체 연도의 공휴일을 입력하세요. 정책 시행 제외는 정책의 실제 시행일에서 설정합니다.', max_chars=10000)
            profile['holidays'] = [v.strip() for v in text.replace(',', '\n').splitlines() if v.strip()]
            with st.expander('월별 상대 활동량 · 기본 1'):
                columns = st.columns(3)
                for i in range(12):
                    key = f'pw_road_month_{i+1}'
                    _seed(key, float(profile['months'][i]))
                    profile['months'][i] = columns[i % 3].number_input(f'{i+1}월 상대 활동량',
                        min_value=0., max_value=100., step=.1, key=key)
        _seed('pw_road_source', profile['source'])
        profile['source'] = st.text_area('활동 패턴 근거·가정', key='pw_road_source', max_chars=2000)
        st.caption('가중치는 전체 연도에서 합계 1로 정규화합니다. 선택한 며칠을 연간 전체 배출량으로 환산하지 않습니다.')
        st.markdown('**준수율 낮음·기준·높음 비교**')
        for plan, column in zip(('A', 'B'), st.columns(2)):
            base = draft['plans'][plan][0].get('compliance_fraction', 1.) if draft['plans'][plan] else 1.
            values = spec['compliance'][plan]
            for i, label in ((0, '낮음'), (2, '높음')):
                key = f'pw_road_{plan}_{label}'
                _seed(key, float(values[i] * 100))
                values[i] = column.number_input(f'{plan}안 {label} 준수율 (%)', min_value=0., max_value=100., step=5., key=key) / 100
            values[1] = base
            column.caption(f'{plan}안 기준 준수율 {base:.1%} · 등록 정책을 따릅니다.')
        st.caption('같은 낮음·기준·높음 여건에서 두 안을 함께 비교합니다. 범위는 입력 가정이며 확률구간이 아닙니다.')
        draft['road_comparison'] = spec
        st.session_state['pw_road_comparison'] = deepcopy(spec)


def render_results(calculation, *, stale):
    analysis = calculation.get('road_analysis')
    if analysis is None:
        return
    st.subheader('도로이동 NOx · 가정별 A/B 비교')
    st.caption('선택 시군구의 도로이동 부문만 포함합니다. 감축량은 기준 − 대안이며 양수가 감소입니다.')
    local = pd.DataFrame(calculation['series'])
    local = local.loc[local.region.eq(analysis['region'])].copy()
    local['cumulative_reduction_tonnes'] = local.groupby('plan').reduction_tonnes.cumsum()
    chart = px.line(local, x='period', y='cumulative_reduction_tonnes', color='plan', markers=True,
        labels={'period': '날짜', 'cumulative_reduction_tonnes': '기간 누적 NOx 감축량 (t)', 'plan': '대안'})
    st.plotly_chart(theme.style_fig(chart), width='stretch')
    baseline = local.loc[local.plan.eq('A')]
    activity = px.line(baseline, x='period', y='reference_emission_tonnes', markers=True,
        labels={'period': '날짜', 'reference_emission_tonnes': '기준 도로이동 NOx 배출량 (t/일)'})
    st.plotly_chart(theme.style_fig(activity), width='stretch')
    profile = analysis['profile']
    st.caption(f'활동 패턴 근거·가정: {profile["source"]}')
    display = pd.DataFrame(analysis['cases'])
    display['case'] = display.case.map(CASES)
    display['preferred'] = display.preferred.map(PREFERRED)
    for key in ('a_compliance', 'b_compliance'):
        display[key] = display[key] * 100
    st.dataframe(display.rename(columns={'case': '가정', 'a_compliance': 'A 준수율 (%)',
        'b_compliance': 'B 준수율 (%)', 'a_reduction_tonnes': 'A 감축량 (t)',
        'b_reduction_tonnes': 'B 감축량 (t)', 'difference_b_minus_a': 'B − A 감축량 (t)', 'preferred': '감축량 비교'}),
        hide_index=True, width='stretch')
    if analysis['ranking_changes']:
        st.warning('가정 범위에서 A/B 순위가 바뀝니다. 준수율 근거를 확인한 뒤 대안을 선택하세요.')
    else:
        st.info('입력한 세 가정에서 A/B 순위 역전은 없습니다.')
    chart_frame = pd.DataFrame(analysis['chart'])
    chart_frame['b_compliance'] *= 100
    sensitivity = px.line(chart_frame, x='b_compliance', y='reduction_tonnes', color='plan',
        labels={'b_compliance': 'B안 준수율 (%) · A안 기준 고정', 'reduction_tonnes': '기간 NOx 감축량 (t)', 'plan': '대안'})
    crossing = analysis['break_even']['b_compliance']
    if crossing is not None:
        sensitivity.add_vline(x=crossing * 100, line_dash='dot', annotation_text=f'동률 {crossing:.2%}')
    st.plotly_chart(theme.style_fig(sensitivity), width='stretch')
    st.write(break_even_text(analysis))
    st.caption('시행일·대상 비중·활동 감소 등 다른 입력은 고정합니다. 비용 우열·농도 예측·실제 정책효과 검증과 구분하세요.')
    st.download_button('준수율 민감도 CSV 내려받기', sensitivity_csv(calculation),
        'clicomap-road-nox-sensitivity.csv', 'text/csv', key='pw_road_sensitivity_csv', disabled=stale)
