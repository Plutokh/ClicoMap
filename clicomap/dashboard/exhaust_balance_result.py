"""Show the exhaust calculation and separately published evidence."""
from plotly.subplots import make_subplots
import streamlit as st

from clicomap.reporting.exhaust_balance import PUBLISHED, RELATIVE, VENTILATION, validate_result
from .theme import style_fig


def _evidence_chart(rows):
    chart = make_subplots(rows=2,cols=1,shared_xaxes=True,vertical_spacing=.13)
    x=[row['계절'] for row in rows]
    for index,(column,unit,color) in enumerate((
        ('농도',rows[0]['농도 단위'],'#176a78'),
        ('배출계수',rows[0]['계수 단위'],'#3365a0'),
    ),1):
        chart.add_scatter(x=x,y=[row[column] for row in rows],text=[row['공표 기간'] for row in rows],
                          mode='markers+lines',name=column,line={'color':color},
                          hovertemplate='%{text}<br>%{y} '+unit,row=index,col=1)
        chart.update_yaxes(title_text=unit,nticks=3,rangemode='tozero',row=index,col=1)
    chart.update_layout(height=196,margin=dict(t=6,b=5,l=4,r=4),showlegend=False)
    st.plotly_chart(style_fig(chart),key='exhaust_season_chart',width='stretch',theme=None,config={'displayModeBar':False})


def _sources(result):
    for note in result['limitations']:
        st.caption(note)
    for source in result['document']['source_snapshot']['sources']:
        st.link_button(source['title'],source['url'])


def render_validation(result):
    validate_result(result)
    st.subheader('자료와 계산 범위')
    st.caption(result['document']['method'])
    _sources(result)


def render(result, *, clarification=None):
    validate_result(result)
    st.subheader(result['title'])
    st.caption(clarification or result['summary'])
    tables = result['tables']
    labels = []
    if RELATIVE in tables:labels.append('입력·산식')
    if PUBLISHED in tables:labels.append('평창 계절 비교')
    tabs=dict(zip([*labels,'자료·해석 범위'],st.tabs([*labels,'자료·해석 범위'])))
    if RELATIVE in tables:
        with tabs['입력·산식']:
            st.caption(result['document']['method'])
            count=len(result['inputs'])
            provided,calculated=tables[RELATIVE][:count],tables[RELATIVE][count:]
            left,right=st.columns(2)
            for column,label,rows in ((left,'입력 비율',provided),(right,'계산 결과',calculated)):
                if rows:
                    column.caption(label)
                    column.dataframe(rows,hide_index=True,width='stretch',height=143)
    if PUBLISHED in tables:
        with tabs['평창 계절 비교']:
            _evidence_chart(tables[PUBLISHED])
            st.caption('위는 공표 관측 농도, 아래는 연구진이 산정한 연율 배출계수입니다.')
            with st.expander('표 1~3 공표값'):
                st.dataframe(tables[PUBLISHED],hide_index=True,width='stretch',height=160)
                st.dataframe(tables[VENTILATION],hide_index=True,width='stretch',height=160)
    with tabs['자료·해석 범위']:
        _sources(result)
