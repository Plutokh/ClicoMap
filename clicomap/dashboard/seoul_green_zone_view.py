"""Matched-day public observations around Seoul's December 2019 enforcement."""
import csv
from io import StringIO
import json
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from .theme import style_fig


DATA = Path(__file__).resolve().parents[1]/'data/static/seoul_green_zone_daily.json'
OUTCOMES = {
    'traffic_hours': ('단속 시간대 전체 통행', '통행/지점'),
    'traffic': ('24시간 전체 통행', '통행/지점'),
    'traffic_other_hours': ('단속 외 시간대 전체 통행', '통행/지점'),
    'no2': ('도시대기 NO₂', 'ppb'),
    'pm25': ('도시대기 PM2.5', 'µg/m³'),
}
REFERENCES = {'reference': '관악·노원', 'neighbors': '용산·성동'}


@st.cache_data(show_spinner=False)
def load():
    return json.loads(DATA.read_text(encoding='utf-8'))


def export(rows):
    stream = StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8-sig')


def render():
    evidence = load()
    left, right = st.columns(2)
    outcome = left.selectbox('관측 지표', list(OUTCOMES), format_func=lambda key: OUTCOMES[key][0])
    is_traffic = outcome.startswith('traffic')
    reference = 'reference' if is_traffic else right.selectbox('비교 측정소', list(REFERENCES), format_func=REFERENCES.__getitem__)
    title, raw_unit = OUTCOMES[outcome]
    control = '서울 간선 분류 지점' if is_traffic else REFERENCES[reference]
    year = right.selectbox('시계열 연도', (2019, 2018)) if is_traffic else st.segmented_control(
        '시계열 연도', (2019, 2018), default=2019, required=True)
    rows = [row for row in evidence['daily'] if row['year'] == year]
    chart = go.Figure()
    for group, name in [('center', '도심'), (reference, control)]:
        chart.add_scatter(x=[row['date'] for row in rows], y=[row[f'{outcome}_{group}'] for row in rows],
                          name=name, mode='lines+markers', connectgaps=False, marker=dict(size=3))
    cutoff = f'{year}-12-01'
    chart.add_vline(x=cutoff, line_dash='dot', line_color='#9a4b20')
    chart.update_layout(height=158, yaxis_title=raw_unit, margin=dict(l=5, r=5, t=14, b=6),
                        legend=dict(orientation='h', y=1.18), xaxis=dict(nticks=6))
    st.plotly_chart(style_fig(chart), theme=None, width='stretch', key='cw_green_zone_daily_chart', config={'displayModeBar': False})
    st.caption('점선은 2019년 본 단속 시작일' if year == 2019 else '점선은 2018년 계절 비교용 기준일')
    branch = evidence['metrics'][outcome][reference]
    main, placebo = branch['main'], branch['placebo']
    unit = '%p' if is_traffic else raw_unit
    if main['status'] == 'available':
        recent = main['years']['2019']
        change_unit = '%' if is_traffic else raw_unit
        st.caption(f'2019년 도심 전후 {recent["changes"][f"{outcome}_center"]:+.2f}{change_unit} · '
                   f'비교지역 차감 {recent["differential"]:+.2f}{unit} · 2018년 차이도 차감 {main["net"]:+.2f}{unit}')
    else:
        st.info('계절까지 맞춘 수치를 계산하기에는 유효일이 부족합니다. 위 시계열에서 관측된 날짜를 확인할 수 있습니다.')
    st.caption(f'같은 날짜를 사용한 관측일 · 시행 전 {main["before_days"]}/28일 · 시행 후 {main["after_days"]}/28일')
    with st.popover('대조 기준과 한계'):
        st.write(f'{title} · 두 해의 11월 3~30일과 12월 1~28일을 같은 달력 날짜로 대조했습니다.')
        if placebo['status'] == 'available':
            st.write(f'단속 전 구간끼리 같은 비교를 하면 {placebo["net"]:+.2f}{unit}입니다. 시행 전에도 있던 변동의 크기를 함께 보여줍니다.')
        else:
            st.write('단속 전 대조 구간의 공통 유효일도 부족해 차이 계산을 보류했습니다.')
        st.write('12월에 서울 미세먼지 시즌제도 시작됐고, 기상과 우회 통행도 달라질 수 있습니다. 표시는 관측 차이입니다.')
        if is_traffic:
            counts = evidence['traffic_sites']
            st.write(f'도심 {len(counts["center"])}개 · 간선 {len(counts["reference"])}개 검지기의 양방향 전체 통행입니다. 5등급 차량 집계는 별도 화면에서 확인합니다.')
        else:
            st.write('도심은 종로구·중구 도시대기 측정소입니다. 지점별 18시간 이상 관측한 일평균을 사용했습니다.')
        st.link_button('TOPIS 공식 교통자료', 'https://topis.seoul.go.kr/refRoom/openRefRoom_2.do')
        st.link_button('AirKorea 최종확정 자료', 'https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123')
    st.download_button('일별 관측 CSV', export(evidence['daily']), 'seoul-green-zone-observations.csv', 'text/csv', on_click='ignore')
