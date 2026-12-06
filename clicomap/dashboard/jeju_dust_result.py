"""Show observed dust-date sensitivity and its evidence in separate views."""

import plotly.graph_objects as go
import streamlit as st

from clicomap.reporting.jeju_dust_review import COMPARISON, DAILY, EVIDENCE, FORECAST, PM, validate_result


def plot(doc, key):
    chart = go.Figure()
    dates = [row['date'] for row in doc['days']]
    for pollutant, label in PM.items():
        chart.add_scatter(name=label, x=dates, y=[row['pairs'][pollutant] for row in doc['days']],
                          mode='lines+markers', connectgaps=False, marker=dict(size=3))
    marked = [row for row in doc['days'] if row['dust'] and row['pairs']['pm10'] is not None]
    if marked:
        chart.add_scatter(name='황사 목측일', x=[row['date'] for row in marked],
                          y=[row['pairs']['pm10'] for row in marked], mode='markers',
                          marker=dict(color='#aa5816', symbol='diamond', size=8))
    chart.update_layout(height=195, margin=dict(l=4, r=4, b=3, t=8), yaxis_title='µg/m³',
                        legend=dict(orientation='h', y=1, yanchor='bottom'))
    chart.update_xaxes(tickformat='%m/%d', type='date')
    st.plotly_chart(chart, key=key, config={'displayModeBar': False}, width='stretch')


def render(result):
    validate_result(result)
    doc = result['document']
    st.subheader(result['title'])
    st.write(result['summary'])
    tabs = [COMPARISON, DAILY, FORECAST, EVIDENCE]
    for tab, name in zip(st.tabs(tabs, default=doc['primary'], key='jeju_dust_'+result['seal'][:12]), tabs, strict=True):
        with tab:
            rows = result['tables'][name]
            if name == COMPARISON:
                st.dataframe(rows, hide_index=True, width='stretch', height='auto', row_height=28,
                             column_order=('물질', '포함 평균 (µg/m³)', '제외 평균 (µg/m³)', '제외−포함 (µg/m³)',
                                           '포함 일수', '제외 후 일수', '유효 목측일'))
                st.caption('차이는 반올림 전 평균으로 계산합니다. 목측 기록이 없는 날의 황사 발생 여부는 확인할 수 없습니다.')
            elif name == EVIDENCE:
                st.dataframe(rows, hide_index=True, width='stretch', height=180, row_height=27,
                             column_order=('구분', '원문', '자료', '확인하는 값'),
                             column_config={'원문': st.column_config.LinkColumn('원문', display_text='열기', width='small')})
                st.caption('청소 효과를 확인하려면 작업일지·교통·기상과 같은 기간의 대조 관측 또는 짝 모의가 필요합니다.')
            elif rows:
                st.dataframe(rows, hide_index=True, width='stretch', height=min(55 + 27*len(rows), 205), row_height=27,
                             column_order=('한국 날짜', '황사 목측', '예보 원문·대상일', 'PM10 (µg/m³)', 'PM2.5 (µg/m³)'))
            else:
                st.caption('선택한 기간의 목측 날짜표에 황사 기록이 없습니다. 예보 원문도 미연결입니다.')
            if name == DAILY and len(doc['days']) > 1:
                with st.expander('일별 관측 그래프'):
                    plot(doc, 'jeju_dust_analysis_plot')
