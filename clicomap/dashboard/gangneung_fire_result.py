"""Expose the fire periods, source timing, and numeric sensitivity separately."""

from datetime import date, timedelta

import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.gangneung_fire_review import AFTER, ALIGNMENT, EVIDENCE, EVENING, OVERVIEW, validate_result


def plot(doc, key):
    chart = go.Figure()
    days = doc['days']
    for label in ('PM10', 'PM2.5'):
        chart.add_scatter(name=label, x=[day['날짜'] for day in days], y=[day[f'{label} (µg/m³)'] for day in days],
                          mode='lines+markers', connectgaps=False, marker=dict(size=5))
    start, last = (date.fromisoformat(doc['dust'][idx]) for idx in (0, -1))
    chart.add_vrect(x0=start.isoformat(), x1=(last+timedelta(days=1)).isoformat(),
                    opacity=.18, fillcolor='#e4a627', layer='below', line_width=0)
    chart.update_layout(height=195, margin=dict(l=4, r=4, b=2, t=7), yaxis_title='µg/m³',
                        legend=dict(orientation='h', y=1, yanchor='bottom'))
    chart.update_xaxes(tickformat='%m/%d', type='date')
    st.plotly_chart(chart, key=key, width='stretch', config={'displayModeBar':False})
    st.caption('음영 · 북강릉 황사 목측일')


def render(result):
    validate_result(result)
    doc = result['document']
    st.subheader(result['title'])
    st.write(result['summary'])
    tabs = [OVERVIEW, AFTER, EVENING, ALIGNMENT, EVIDENCE]
    for tab, name in zip(st.tabs(tabs, default=doc['primary'], key='gangneung_fire_'+result['seal'][:12]), tabs, strict=True):
        with tab:
            rows = result['tables'][name]
            if name == EVIDENCE:
                priority = {'복구장비 가동·연료': 0, '발생·주불 진화': 1, '황사 목측 날짜': 2, '위성·풍향': 3}
                rows = sorted(rows, key=lambda row: priority.get(row['자료·조건'], 4))
            st.dataframe(rows, hide_index=True, width='stretch', height=min(54 + 28*len(rows), 188), row_height=28)
            if name in (OVERVIEW, AFTER):
                st.caption('황사 시간 수는 황사가 기록된 날짜에 속한 시간을 셉니다. 실제 황사 지속시간은 별도 관측이 필요합니다.')
            if name == OVERVIEW:
                with st.expander('일별 농도와 황사 목측일'):
                    plot(doc, 'gangneung_fire_analysis_plot')
            elif name == EVENING:
                st.caption('제외−포함의 차이는 반올림 전 값으로 계산했습니다.')
            elif name == ALIGNMENT:
                st.caption('화점의 통과 시각, 지상 1시간 농도, 기상 관측 시각을 각각 기록합니다.')
            elif name == EVIDENCE:
                with st.expander('공개 원자료 링크'):
                    for row in doc['source_snapshot']['sources']:
                        st.link_button(row['title'], row['url'])
