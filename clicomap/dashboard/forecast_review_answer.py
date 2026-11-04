"""Compact comparison of frozen predictions with observed holdout dates."""
import pandas as pd
import plotly.graph_objects as go
import re
import streamlit as st

from clicomap.data_access.forecast_review import METHODS
from .theme import style_fig


def basis(result,height=180):
    with st.container(height=height,border=False):
        st.dataframe(result['inputs'],height=138,hide_index=True,width='stretch')
        st.caption('오차·구간 점수는 낮을수록 양호합니다. 목표90% 범위도 실제 포함률은 다를 수 있습니다. 유효 쌍이 없는 지역·일 '+f"{result['document']['missing_pairs']:,}"+'개는 제외했습니다.')
        for text in result['limitations']:st.caption(text.replace('~','–'))


def render(result):
    from clicomap.reporting.forecast_review import validate_result
    validate_result(result);d=result['document']
    st.subheader('학습 밖 기간의 예측·관측 검토')
    st.caption(f"{d['region_name']} · {d['start']}~{d['end']} · 이미 확인한 기간의 후향 비교 · 현재 예보·정책효과 검증 아님")
    a,b,c=st.columns(3)
    a.metric('유효 예측·관측 쌍',f"{d['pairs']:,} 지역·일")
    base=next(x for x in d['scores'] if x['model']=='hybrid_cqr' and x['subset']=='all')
    b.metric('기존 보정 평균오차',f"{base['mae']:.2f} µg/m³")
    question=result['adapter_request']['question'];high_first=bool(re.search(r'고농도|과소|급상승',question))
    if high_first:
        event=next(x for x in d['scores'] if x['model']=='hybrid_cqr' and x['subset']=='35')
        c.metric('35 초과 · 기존 보정 포함',f"{event['hits']}/{event['n']} 지역·일" if event['n'] else '해당 관측 없음',help='관측35µg/m³ 초과 기준입니다. 전체 포함률과 구분합니다. 적은 사건으로 일반적인 고농도 정확도를 인증하지 않습니다.')
    else:c.metric('기존 보정 실제 포함률',f"{base['coverage']:.1%}")
    default='고농도·급상승' if high_first else '예측·관측' if re.search(r'그래프|시계열|날짜별|일별',question) else '모델별 오차'
    general,high,series,limits=st.tabs(['모델별 오차','고농도·급상승','예측·관측','학습 경계·한계'],default=default,key='forecast_review_tabs_'+result['seal'][:12])
    def number(v):return None if v is None else round(v,2)
    with general:
        rows=[{'방법':x['label'],'평균절대오차':number(x['mae']),'제곱근평균오차':number(x['rmse']),
            '범위포함':f"{x['hits']}/{x['n']}",'평균폭':number(x['width']),'구간점수':number(x['interval_score'])} for x in d['scores'] if x['subset']=='all']
        st.dataframe(rows,height=184,row_height=22,hide_index=True,width='stretch',
            column_config={'평균절대오차':st.column_config.NumberColumn('평균절대오차 ↓',format='%.2f'),
                '제곱근평균오차':st.column_config.NumberColumn('제곱근평균오차 ↓',format='%.2f'),
                '평균폭':st.column_config.NumberColumn(format='%.2f'),'구간점수':st.column_config.NumberColumn('구간점수 ↓',format='%.2f',help='낮을수록 양호합니다. 지나치게 넓은 범위와 실제 관측을 놓친 범위를 함께 평가합니다.')})
    with high:
        labels={'35':'관측35µg/m³ 초과','P80':'과거 지역P80 초과','onset35':'35 초과 급상승'}
        subset=st.segmented_control('고농도 기준',list(labels),format_func=labels.get,default='35',key='forecast_review_subset',label_visibility='collapsed') or '35'
        rows=[]
        for x in d['scores']:
            if x['subset']!=subset:continue
            rows.append({'방법':x['label'],'사례/날짜':f"{x['n']}/{x['dates']}",'평균편향':number(x['bias']),
                '과소예측비율':'사례 없음' if x['under_rate'] is None else f"{x['under_rate']:.1%}",'범위포함':f"{x['hits']}/{x['n']}",'구간점수':number(x['interval_score'])})
        if any(x['사례/날짜']!='0/0' for x in rows):
            st.dataframe(rows,height=150,row_height=16,hide_index=True,width='stretch',column_config={
                '평균편향':st.column_config.NumberColumn('평균편향 · 음수=과소',format='%.2f'),
                '사례/날짜':st.column_config.TextColumn(help='지역·일 개수/서로 다른 날짜 수입니다. 같은 날짜의 여러 구는 독립 사건이 아닙니다.'),
                '구간점수':st.column_config.NumberColumn(format='%.2f',help='낮을수록 양호합니다. 급상승은 전일35 이하→당일35 초과이며 공식 발령 판단이 아닙니다.')})
        else:st.info('선택한 기간에 해당 기준을 넘은 관측이 없습니다. 고농도 성능을0점 또는100%로 채점하지 않습니다.')
    with series:
        model=st.selectbox('표시 방법',list(METHODS),format_func=METHODS.get,index=1,key='forecast_review_method',label_visibility='collapsed')
        data=pd.DataFrame([x for x in d['daily'] if x['model']==model])
        fig=go.Figure()
        fig.add_scatter(x=data.date,y=data.lower,name='하한',mode='lines',line=dict(width=0))
        fig.add_scatter(x=data.date,y=data.upper,name='목표90% 범위',mode='lines',fill='tonexty',line=dict(width=0),fillcolor='rgba(39,125,121,.15)')
        fig.add_scatter(x=data.date,y=data.predicted,name='예측',mode='lines+markers',line=dict(color='#277d79'),marker=dict(size=3))
        fig.add_scatter(x=data.date,y=data.observed,name='실제 관측',mode='lines+markers',line=dict(color='#c87120'),marker=dict(size=3))
        fig.update_layout(height=150,margin=dict(t=4,b=4),yaxis_title='PM2.5 (µg/m³)',legend=dict(orientation='h',y=-.23))
        st.plotly_chart(style_fig(fig),width='stretch',key='forecast_review_series')
    with limits:
        basis(result)
