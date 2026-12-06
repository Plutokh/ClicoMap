"""Trace the shutdown evidence and the dated validation at the same receptor."""

from math import log1p

import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.boryeong_shutdown import load_wind

from . import boryeong_wind
from .result_overview import _draw, result_header
from .shutdown_comparison import COMPARE_VIEW
from .side_panel import docked, select
from .theme import palette


PANEL = 'cw_boryeong_shut_detail'
FEATURE_LABELS = {
    'regional_pm25': '비교 3지역 PM₂.₅ 평균', 'temperature_c': '기온 °C', 'humidity_pct': '상대습도 %',
    'wind_u_ms': '동서 바람 m/s', 'wind_v_ms': '남북 바람 m/s', 'log_mixing_height': 'log(1+혼합층 높이 m)',
    'log_rain': 'log(1+강수량 mm)',
}


def figure(case):
    rows = case['rows']
    chart = go.Figure()
    for key, label, color, width, dash in (
        ('observed', '실제 관측', palette()['text'], 2.1, 'solid'),
        ('without', '미시행 추정 · 지역·기상', '#a26943', 1.5, 'dash'),
        ('applied', '시행 추정 · 독립 평가', '#16796a', 2.1, 'solid'),
    ):
        chart.add_scatter(x=[row['period'] for row in rows], y=[row[key] for row in rows], name=label,
                          mode='lines', line=dict(color=color, width=width, dash=dash), connectgaps=False,
                          hovertemplate='%{y:.2f} µg/m³<extra>%{fullData.name}</extra>')
    first, cutoff = case['periods']['policy'][0], case['periods']['applied_holdout'][0]
    chart.add_vrect(x0=first, x1=cutoff, fillcolor='#bca780', opacity=.14, layer='below', line_width=0)
    chart.add_vline(x=cutoff, line=dict(color='#8d8069', width=1, dash='dot'))
    chart.update_xaxes(tickformat='%-m월 %-d일', tickmode='array',
                       tickvals=['2018-03-01', '2018-04-01', '2018-05-01', '2018-06-01', '2018-06-30'],
                       hoverformat='%Y-%m-%d')
    chart.update_yaxes(title='PM₂.₅ (µg/m³)', rangemode='tozero')
    chart.update_layout(hovermode='x unified')
    return chart


def _daily_equation(case):
    st.markdown('### 독립 평가일에 사용한 입력과 식')
    dates = [row['period'] for row in case['rows'] if row['scored']]
    selected = st.selectbox('대입값을 볼 날짜', dates, key='cw_boryeong_shut_date')
    day = next(row for row in case['daily_inputs'] if row['date'] == selected)
    model = case['analysis']['coefficients']['without']
    values = {**day, 'log_mixing_height': log1p(day['pblh_m']), 'log_rain': log1p(day['precipitation_mm'])}
    st.dataframe([{'입력': FEATURE_LABELS[name], '대입값': round(values[name], 4), '계수': round(slope, 5),
                   '기여량 (µg/m³)': round(values[name] * slope, 4)}
                  for name, slope in model['features'].items()], hide_index=True, width='stretch', height=230)
    shift = case['analysis']['applied_shift']
    st.code(f"미시행 = max(0, 절편 {model['intercept']:+.3f} + 각 입력×계수 합계) = {day['without']:.2f}\n"
            f"시행 = max(0, {day['without']:.2f} {shift:+.2f}) = {day['applied']:.2f} µg/m³\n"
            f"실제 관측 {day['observed']:.2f} µg/m³ · 유효 시간 {day['valid_hours']}/24", language=None)


def _audit(case):
    st.markdown('### 가상 시행주에서 생긴 차이')
    st.caption('10~12월의 지정 조치 밖에서 보령 관측−미시행 추정을 계산했습니다. 음수는 관측이 낮아서 감축처럼 보인 주입니다.')
    threshold = case['threshold']
    weeks = case['analysis']['placebo']['windows']
    chart = go.Figure(go.Bar(x=[row['start'] for row in weeks], y=[row['delta'] for row in weeks],
                             marker_color=['#a26943' if row['delta'] <= -threshold else '#7794a6' for row in weeks],
                             hovertemplate='%{x} 시작 주 · %{y:+.2f} µg/m³<extra></extra>'))
    chart.add_hline(y=-threshold, line_dash='dash', line_color='#806449')
    chart.update_yaxes(title='관측−미시행 (µg/m³)')
    _draw(chart, 'cw_boryeong_shut_placebos', height=200)
    st.caption(f'점선은 −{threshold:g} µg/m³ 검출 기준입니다. 가상 시행주 10~90백분위 평균잔차를 독립 평가의 오차에 반영한 '
               '민감도 범위이며 확률적 신뢰구간과는 해석이 다릅니다.')


def _detail(case):
    st.caption('미시행 추정은 2018년 1–2월·7–9월에 적합했습니다. 같은 날의 대전 유성·청주 흥덕·전주 덕진 관측과 '
               '보령 ERA5를 사용한 사후 비교입니다. 3–4월 시행일에서 얻은 보정값은 5–6월에 고정해 검증했습니다.')
    baseline = case['analysis']['evaluation']['baseline']
    st.caption(f"미시행 평가 {baseline['days']}일의 평균 절대오차는 지역 관측만 사용했을 때 "
               f"{baseline['regional_only']:.2f}, 기상을 더했을 때 {baseline['without']:.2f} µg/m³였습니다.")
    _daily_equation(case)
    _audit(case)
    st.markdown('### 공개 기록과 모의 비교')
    report = case['operation']['government_maximum_impact_grid']
    st.write(f'국립환경과학원은 보령 최대영향 격자의 4개월 평균을 '
             f'{report["without"]:.1f} → {report["applied"]:.1f} µg/m³로 모의했습니다. '
             '이 화면의 대천2동 측정소와 공간 기준이 다릅니다.')
    st.caption('PM₂.₅ 환산 487 t에는 총먼지·SOx·NOx의 1·2차 환산이 포함됩니다. '
               '배출 삭감량을 일별 농도 식에 직접 대입하지 않았습니다. 대조 지역의 대기 수송과 발전 대체는 별도 자료가 필요합니다.')
    for source in case['sources']:
        st.markdown(f"[{source['title']}]({source['url']})")


def render(result, case):
    analysis = case['analysis']
    baseline, applied = (analysis['evaluation'][name] for name in ('baseline', 'applied'))
    effect, placebos = analysis['effect'], analysis['placebo']
    low, high = effect['placebo_sensitivity']
    operation = case['operation']
    emissions = operation['period_emission_reduction_tonnes']
    try:
        wind = load_wind()
    except (OSError, ValueError, KeyError):
        wind = None
    wind_panel = (result['seal'], 'wind')

    def actions():
        st.button('삼천포와 비교', key='cw_boryeong_shut_compare', on_click=select, args=(COMPARE_VIEW, result['seal']))
        if wind is not None:
            st.button('풍향 재검증', key='cw_boryeong_shut_wind_open', on_click=select,
                      args=(PANEL, wind_panel))
        st.button('검증 상세', key='cw_boryeong_shut_open', on_click=select, args=(PANEL, result['seal']))

    result_header(case['title'], actions, subtitle=f"{case['scope']} · 독립 평가 5–6월 {applied['days']}일")
    stages = (
        ('가동중단 기록', f"2기 · 합계 {sum(operation['units_mw']):,} MW", '실제 시행 보고 · 3–6월'),
        ('배출 감축 집계', f"NOₓ {emissions['nox']:,} t · SOₓ {emissions['sox']:,} t",
         f"총먼지 {emissions['tsp']} t · 정부 TMS 기반 집계"),
        ('대천2동 농도 대조', f"{effect['observed_minus_without']:+.2f} µg/m³", '독립 기간의 관측−미시행 추정'),
    )
    with st.container(key='cw_policy_validation_summary'):
        for panel, (label, value, basis) in zip(st.columns(3, gap='small'), stages, strict=True):
            panel.caption(label)
            panel.markdown(f'**{value}**')
            panel.caption(basis)
    st.markdown(f"**순효과 판단 보류**　위약 민감도 {low:+.2f} ~ {high:+.2f} µg/m³ · "
                f"조치 밖 {len(placebos['windows'])}주 중 {placebos['false_positive_windows']}주가 감축처럼 표시")
    if wind is not None:
        boryeong_wind.summary(wind[1])
    else:
        st.caption(f"**평균 절대오차** · 미시행 {baseline['days']}일, 지역만 {baseline['regional_only']:.2f} → 기상 추가 {baseline['without']:.2f} · "
                   f"시행 {applied['days']}일, 미시행 추정 {applied['without']:.2f} → 시행 보정 {applied['applied']:.2f} µg/m³")
    st.caption(case['calculation'])
    _draw(figure(case), 'cw_boryeong_shut_chart', height=255)
    st.caption('음영 3–4월은 시행 보정에 사용했습니다. 시행 추정선은 보정에 쓰지 않은 5–6월에 표시합니다. '
               '호기별 일별 발전량·배출량과 대체발전의 영향은 확인이 필요합니다.')
    if wind is not None and st.session_state.get(PANEL) == wind_panel:
        with docked('풍향에 따른 보령 가동중단 재검증', PANEL), st.container(key='cw_result_detail_content'):
            boryeong_wind.detail(*wind)
    elif st.session_state.get(PANEL) == result['seal']:
        with docked('보령 가동중단 검증 상세', PANEL), st.container(key='cw_result_detail_content'):
            _detail(case)
