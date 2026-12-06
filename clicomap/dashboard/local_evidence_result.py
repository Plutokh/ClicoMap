"""Show local measurements and the evidence labels of saved inputs."""

from urllib.parse import urlsplit

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.assistant.local_evidence_question import input_review
from clicomap.reporting.local_observations import validate_result
from clicomap.reporting.worked_model import _n

from .theme import style_fig


def observations(result):
    validate_result(result)
    doc = result['document']
    st.subheader(doc['request']['region_name']+' · PM2.5 실측 자료')
    st.dataframe(result['tables']['기간별 관측과 유효일'],hide_index=True,width='stretch',
                 column_config={'PM2.5(µg/m³)':st.column_config.NumberColumn(format='%.2f')})
    periods = [row['period'] for row in doc['periods']]
    monthly = [row for row in doc['observation']['monthly'] if any(row['month'].startswith(p) for p in periods)]
    if any(row['pm25'] is not None for row in monthly):
        frame = pd.DataFrame(monthly)
        dates = pd.to_datetime(frame['month'],format='%Y-%m')
        series = frame.set_index(dates).reindex(pd.date_range(dates.min(),dates.max(),freq='MS'))
        fig = go.Figure(go.Scatter(x=series.index,y=series['pm25'],mode='lines+markers',connectgaps=False,
                                   customdata=series[['valid_days','expected_days']],
                                   hovertemplate='%{x|%Y-%m} · %{y:.2f} µg/m³<br>유효 %{customdata[0]}/%{customdata[1]}일<extra></extra>'))
        fig.update_layout(height=199,yaxis_title='PM2.5 (µg/m³)',margin=dict(l=10,r=10,t=8,b=16))
        st.plotly_chart(style_fig(fig),theme=None,width='stretch',config={'displayModeBar':False},key='cw_local_pm')
    else:
        st.caption('선택한 기간의 유효 관측을 확인하지 못했습니다.')
    st.caption('시군구 관측의 유효일 평균입니다. 시설·도로의 정책 감축량에는 해당 대상의 전후 자료와 비교 기준이 필요합니다.')
    if sources := doc['source_snapshot']['sources']:
        st.link_button(sources[0]['title'],sources[0]['url'])


def review(result,revision):
    st.subheader(f'계산 기록 #{revision} · 자료 구분')
    st.caption(result['title']+' · 기록에 사용된 값과 근거를 읽어옵니다.')
    rows = input_review(result)
    if rows:
        def display(row):
            value = row['실제 적용값']
            if type(value) in (int,float):
                return _n(value,0 if row['단위']=='원' else 8)
            return '미확보' if value is None else str(value)

        table = pd.DataFrame([{**row,'실제 적용값':display(row)} for row in rows])
        st.dataframe(table,hide_index=True,width='stretch',height=244)
    else:
        st.caption('이 기록의 입력 목록에서 출처와 적용 범위를 확인할 항목을 찾지 못했습니다.')
    st.caption('관측으로 표기된 항목의 현장 적용 여부는 대상·기간·측정 범위를 원문과 대조해야 확인할 수 있습니다.')
    snapshot = result['document'].get('source_snapshot')
    if isinstance(snapshot,dict):
        sources = snapshot.get('sources') or (snapshot.get('catalog') or {}).get('sources') or ()
        with st.expander('기록에 연결된 원문과 해석 범위'):
            for item in sources:
                if isinstance(item,dict) and isinstance(item.get('url'),str) and urlsplit(item['url']).scheme=='https':
                    st.link_button(item.get('title','출처 자료'),item['url'])
            for note in result['limitations']:
                st.caption(note)
