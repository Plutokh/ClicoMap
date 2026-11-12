"""Show the same road and direction's measured PM10 next to the scenario."""
from collections import Counter

import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.road_dust_observations import PUBLIC_URL, by_segment
from .theme import style_fig


def plot_observations(timestamps, concentrations, registered=()):
    figure = go.Figure(go.Scatter(x=timestamps, y=concentrations, mode='markers', name='관측 PM10',
                                  marker=dict(color='#3971bb', size=8)))
    for timestamp in registered:
        figure.add_vline(x=timestamp, line_color='#a26032', line_dash='dot')
    figure.update_layout(height=158, margin=dict(l=5, r=5, t=4, b=6), yaxis_title='PM10 (µg/m³)', yaxis_rangemode='tozero')
    st.plotly_chart(style_fig(figure), width='stretch', theme=None, config={'displayModeBar': False})


def render(region):
    try:
        segments = by_segment(region)
    except (OSError, ValueError):
        st.caption('저장된 공개 관측을 불러올 수 없습니다.')
        return
    if not segments:
        st.caption('지정한 지역의 관측이 연결되면 같은 도로 구간의 관측을 볼 수 있습니다.')
        st.link_button('한국환경공단 도로별 관측 검색', PUBLIC_URL)
        return
    st.caption(f"요청 지역의 공개 기록 {sum(map(len, segments.values()))}건. 시작점과 종점이 같은 구간을 선택하세요.")
    names = Counter(key[0] for key in segments)

    def option(key):
        road, start, end = key
        suffix = f' · {start} → {end}' if names[road] > 1 else ''
        return f'{road}{suffix} · {len(segments[key])}건'

    key = st.selectbox('공개 관측 구간', list(segments), format_func=option, index=None, key='cw_road_observed_'+str(region),
                       placeholder='관측할 도로 구간을 선택하세요')
    if key:
        rows = segments[key]
        st.caption(f'{key[1]} → {key[2]}')
        plot_observations([row['date']+' '+row['time'] for row in rows], [row['pm10_ug_m3'] for row in rows])
        st.dataframe([{'측정일시': row['date']+' '+row['time'], 'PM10 (µg/m³)': row['pm10_ug_m3'],
                       '측정거리(km)': row['length_km'], '기온(℃)': row['temperature_c'], '습도(%)': row['humidity_pct']}
                      for row in rows], hide_index=True, height=132, width='stretch')
        st.caption('공개된 측정 시점만 표시합니다. 약제 시행일과 대조 구간이 연결되면 정책 효과를 별도로 검증할 수 있습니다.')
    st.link_button('한국환경공단 공개 원표', PUBLIC_URL)
