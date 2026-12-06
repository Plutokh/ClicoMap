"""Show the road study's hourly observations and the comparison calculation."""
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from clicomap.reporting.road_hourly_case import CONTRAST, HOURLY, PRIOR, PRIOR_DAILY, SENSITIVITY, TRAFFIC, validate_result
from .theme import style_fig


def _figure(labels):
    figure = make_subplots(rows=len(labels), cols=1, shared_xaxes=True, vertical_spacing=.12)
    figure.update_layout(height=195, margin=dict(l=6,r=8,t=10,b=4),
                         legend=dict(orientation='h',yanchor='bottom',y=1.02,font=dict(size=10)))
    for index, label in enumerate(labels,1):
        figure.update_yaxes(title_text=label, row=index, col=1, rangemode='tozero', nticks=4)
        figure.add_vline(x='09:00', line=dict(color='#64748b',dash='dot',width=1), row=index, col=1, exclude_empty_subplots=False)
    return figure


def _plot(figure, key):
    st.plotly_chart(style_fig(figure), key=key, width='stretch', theme=None, config={'displayModeBar':False})


def _concentrations(rows, doc):
    labels = doc['focus']
    figure = _figure([f'{label} µg/m³' for label in labels])
    for index,label in enumerate(labels,1):
        for column, name, color in (('도로변','도로변','#088176'),('측정소',doc['station'],'#3268ac')):
            matched = [row['현장 시각' if column == '도로변' else '측정소 원문 시각'] for row in rows]
            figure.add_trace(go.Scatter(x=[row['현장 시각'] for row in rows], y=[row[f'{column} {label}'] for row in rows],
                                        customdata=matched, mode='lines+markers', connectgaps=False, name=name, legendgroup=column,
                                        showlegend=index==1, line=dict(color=color),
                                        hovertemplate='현장 %{x} · 원문 %{customdata}<br>%{y} µg/m³'),row=index,col=1)
    _plot(figure,'road_hourly_concentration')


def _traffic(rows):
    figure = _figure(['대/시간','km/h'])
    for index,unit in enumerate(('대/시간','km/h'),1):
        for direction,color in (('사당 방향','#088176'),('서울대입구 방향','#3268ac')):
            figure.add_trace(go.Scatter(x=[row['시각'] for row in rows],y=[row[f'{direction}({unit})'] for row in rows],
                                        mode='lines+markers',name=direction,legendgroup=direction,
                                        showlegend=index==1,line=dict(color=color)),row=index,col=1)
    _plot(figure,'road_hourly_traffic')


def _table(rows, height):
    if rows:
        st.dataframe(rows, width='stretch', height=height, hide_index=True)
    else:
        st.info('선택한 시각에 두 지점의 유효 관측이 함께 있는 전후 표본이 부족합니다.')


def render_validation(result):
    validate_result(result)
    st.subheader('현장 관측과 비교 기준')
    st.caption(result['document']['method'])
    _table(result['tables'][CONTRAST],111)
    st.caption(result['limitations'][2])
    st.caption(result['limitations'][4])


def render(result):
    validate_result(result)
    doc, tables = result['document'], result['tables']
    st.subheader(result['title'])
    st.caption(result['summary'])
    concentration, traffic, comparison, source = st.tabs(['농도 시계열','교통량·속도','전후 비교','원자료·출처'])
    with concentration:
        _concentrations(tables[HOURLY],doc)
        st.caption('점선은 청소차 통과 표기 시각(09시)입니다. 선이 끊긴 곳은 관측 공백입니다. 06시의 집계 포함 여부는 원자료에 표시합니다.')
    with traffic:
        _traffic(tables[TRAFFIC])
        st.caption('위는 방향별 교통량, 아래는 같은 시각의 방향별 통행속도입니다.')
    with comparison:
        st.caption(doc['method'])
        st.caption('두 지점이 모두 측정된 시각을 사용하므로 도로변 단독 변화와 집계 기준이 다를 수 있습니다.')
        paired, prior, sensitivity = st.tabs(['당일 같은 시간대','직전 7일','측정소·시간 민감도'])
        with paired:
            _table(tables[CONTRAST],111)
        with prior:
            st.caption('비교 측정소의 이전 7일에서 당일 비교에 쓰인 시각만 골라 각각 후 평균 − 전 평균을 구했습니다.')
            _table(tables[PRIOR],111)
            with st.expander('날짜별 변화'):
                _table(tables[PRIOR_DAILY],190)
        with sensitivity:
            st.caption('현장 표기에 −1·0·+1시간을 더해 측정소 원문의 행을 읽은 결과입니다.')
            _table(tables[SENSITIVITY],165)
    with source:
        raw, provenance = st.tabs(['시간별 원값','자료 출처와 해석 범위'])
        with raw:
            _table(tables[HOURLY],180)
        with provenance:
            for column,item in zip(st.columns(2),doc['source_snapshot']['sources']):
                column.link_button(item['title'],item['url'])
            st.caption(result['limitations'][2])
            with st.expander('측정 방식과 해석 범위'):
                for rule in result['limitations']:
                    st.caption(rule)
