"""A compact answer to an archived concentration question."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .theme import style_fig


def render(result):
    from clicomap.reporting.forecast_outlook import validate_result
    validate_result(result)
    d = result['document']; f = d['forecast']
    st.subheader('과거 농도 전망과 실제 관측')
    st.caption(f"과거 재현 · {d['region_name']} · {d['issue_date']} 관측 기준 → {d['target_date']} 대상 · 현재 예보 아님")
    point, interval, measured = st.columns([1,1.4,1])
    point.metric('예상 농도',f"{f['center']:.1f} µg/m³")
    interval.metric('예상 범위 · 목표 90%',f"{f['lower']:.1f}–{f['upper']:.1f} µg/m³")
    measured.metric('실제 관측',f"{f['observed']:.1f} µg/m³" if f['observed'] is not None else '보유 원장에 없음')
    outlook, basis = st.tabs(['전망·실제 관측','조건·해석 범위'])
    with outlook:
        history = pd.DataFrame(d['history'])
        fig = go.Figure()
        fig.add_scatter(x=history.date,y=history.pm25,name='기준일까지의 관측',mode='lines',connectgaps=False,
                        line=dict(color='#277d79'))
        fig.add_scatter(x=[d['target_date']],y=[f['center']],name='예상 · 범위',mode='markers',
                        marker=dict(color='#c87120',size=10,symbol='diamond'),
                        error_y=dict(type='data',symmetric=False,array=[f['upper']-f['center']],arrayminus=[f['center']-f['lower']]))
        if f['observed'] is not None:
            fig.add_scatter(x=[d['target_date']],y=[f['observed']],name='대상일 실제 관측',mode='markers',
                            marker=dict(color='#633a81',size=9))
        fig.update_layout(height=180,yaxis_title='PM2.5 (µg/m³)',margin=dict(t=8,b=8),legend=dict(orientation='h',y=-.22))
        st.plotly_chart(style_fig(fig),width='stretch',key='cw_forecast_history')
    with basis:
        st.write('지역·대상일을 정확히 맞춘 보유 원장의 전망과 실제 관측을 대조합니다. 목표일 실제 관측은 채점용으로 분리했습니다.')
        for item in result['limitations']:st.caption(item)
