"""Show weather reconstruction as a separate view of the Seoul comparison."""

import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from clicomap.data_access.paired_daily_pm25 import load_rotation_case, load_rotation_weather
from .theme import palette, style_fig


POLICY_VIEW = '정책 적용·미적용'
WEATHER_VIEW = '기상 반영·관측'
WEATHER_NAME = '기상 반영 재구성'
COMPARISON_NAME = '전날 관측 기반'
ERA5_URL = 'https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels?tab=overview'


def available_data(case=None):
    try:
        return load_rotation_weather(case if case is not None else load_rotation_case())
    except (OSError, KeyError, TypeError, ValueError):
        return None


def mode(evidence, key):
    if evidence is None:
        return POLICY_VIEW
    return st.segmented_control('농도 비교 방식', (POLICY_VIEW, WEATHER_VIEW), default=POLICY_VIEW,
                                required=True, label_visibility='collapsed', key=key) or POLICY_VIEW


def holdout_line(evidence):
    overall = evidence['holdout']['overall']
    high = evidence['holdout']['high']
    return (f'2024–25년 독립 기간 · {overall["district_days"]:,} 구×일 MAE '
            f'{overall["lag_only"]:.2f} → {overall["weather"]:.2f} µg/m³ '
            f'· 고농도 {high["lag_only"]:.2f} → {high["weather"]:.2f}')


def signal_line(row):
    signals = row['signals']
    return (f'ERA5 서울 평균 · 풍속 {signals["wind_ms"]:.1f} m/s · 상대습도 {signals["humidity_pct"]:.0f}% '
            f'· 혼합층 {signals["mixing_height_m"]:.0f} m')


def method_note(evidence):
    st.caption(holdout_line(evidence))
    st.caption('과거 농도 재구성 · 정책 효과와 별도 · 기상은 서울 공통, 구별 차이는 전날 관측과 구별 특성 반영')


def method_detail(evidence):
    with st.popover('기상 입력·검증 기준'):
        st.caption('전날 PM₂.₅와 당일 ERA5 기온·습도·바람·혼합층 높이·강수를 사용합니다. '
                   '도시 농도를 계산한 뒤 전날 구별 관측 편차와 구별 효과를 반영합니다.')
        st.caption('2019–23년 겨울 자료로 학습하고 2024–25년 같은 달을 검증했습니다. '
                   '고농도는 관측 35 µg/m³ 초과 구×일입니다. 2018년 사건에는 후대 자료로 학습한 계수를 적용했습니다.')
        st.caption('당일 기상은 사후 재분석입니다. 실시간 예보와 정책에 따른 농도 차이는 별도 검증 대상입니다.')
        for year in ('2024', '2025'):
            row = evidence['holdout'][year]
            st.caption(f'{year}년 · {row["days"]}일 · MAE {row["lag_only"]:.2f} → {row["weather"]:.2f} µg/m³')
        st.markdown(f'[Copernicus ERA5 자료]({ERA5_URL})')


def figure(rows, issued, selected=None, *, height=304):
    colors = palette()
    chart = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[.68, .32], vertical_spacing=.12)
    days = [int(row['date'][-2:]) for row in rows]
    for key, name, color, dash in (
        ('observed', '실제 관측', colors['text'], 'solid'),
        ('lag_only', COMPARISON_NAME, '#997854', 'dash'),
        ('weather', WEATHER_NAME, colors['accent'], 'solid'),
    ):
        chart.add_scatter(x=days, y=[row[key] for row in rows], name=name, mode='lines+markers',
                          line=dict(color=color, width=2, dash=dash), marker=dict(size=5), connectgaps=False,
                          hovertemplate='%{y:.2f} µg/m³', row=1, col=1)
    shifts = [row['weather_shift'] for row in rows]
    hover_fields = ('wind_ms', 'humidity_pct', 'mixing_height_m', 'temperature_c', 'rain_mm')
    chart.add_trace(go.Bar(
        x=days, y=shifts, name='기상 입력에 따른 농도 추정 차이', showlegend=False,
        marker_color=[colors['accent'] if shift < 0 else '#ba6548' for shift in shifts],
        customdata=[[row['signals'][field] for field in hover_fields] for row in rows],
        hovertemplate=('%{y:+.2f} µg/m³<br>풍속 %{customdata[0]:.1f} m/s · 상대습도 %{customdata[1]:.0f}%'
                       '<br>혼합층 %{customdata[2]:.0f} m · 기온 %{customdata[3]:.1f} °C'
                       ' · 강수 %{customdata[4]:.1f} mm<extra>서울 공통 기상 반영 차이</extra>'),
    ), row=2, col=1)
    if selected:
        chart.add_vline(x=int(selected[-2:]), line=dict(color=colors['text_muted'], width=1, dash='dot'))
    ticks = [f'{day}일'+(' · 시행' if row['date'] in issued else '') for day, row in zip(days, rows, strict=True)]
    chart.update_xaxes(tickmode='array', tickvals=days, ticktext=ticks, range=[days[0]-.5, days[-1]+.5])
    chart.update_yaxes(title='PM₂.₅ (µg/m³)', rangemode='tozero', automargin=True, row=1, col=1)
    chart.update_yaxes(title='기상 차이 (µg/m³)', rangemode='tozero', automargin=True, row=2, col=1)
    chart.update_layout(height=height, margin=dict(l=4, r=8, t=32, b=8), hovermode='x unified',
                        legend=dict(orientation='h', y=1.01, x=0, yanchor='bottom', font=dict(size=11)), font=dict(size=11))
    return style_fig(chart)
