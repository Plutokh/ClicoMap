"""Compact paired-clock result; question focus determines the first tab."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.forecast_input_clock import METHODS
from clicomap.planning.forecast_input_clock import label as clock_label
from clicomap.planning.forecast_input_clock_focus import label as focus_label


def comparison_rows(rows,measure='error'):
    output=[]
    for model,label in METHODS.items():
        left=next(s for s in rows if s['model']==model and s['horizon']==1)
        right=next(s for s in rows if s['model']==model and s['horizon']==2)
        number=lambda x:None if x is None else round(x,2)
        coverage=lambda s:'해당 관측 없음' if not s['n'] else f"{s['hits']}/{s['n']} ({s['coverage']:.1%})"
        if measure in ('underprediction','overprediction','bias'):
            record={'방법':label,'전날 편향':number(left['bias']),'이틀 전 편향':number(right['bias'])}
            if measure!='bias':
                key,word=('under_rate','과소예측') if measure=='underprediction' else ('over_rate','과대예측')
                rate=lambda s:'해당 관측 없음' if s.get(key) is None else f"{s[key]:.1%}"
                record.update({'전날 '+word:rate(left),'이틀 전 '+word:rate(right)})
            record.update({'전날까지 포함':coverage(left),'이틀 전까지 포함':coverage(right)})
            output.append(record)
        else:
            key,word=('width','범위 폭') if measure in ('range','coverage') else ('mae','MAE')
            output.append({'방법':label,'전날 '+word:number(left[key]),'이틀 전 '+word:number(right[key]),
                '전날까지 포함':coverage(left),'이틀 전까지 포함':coverage(right),'전날 구간점수':number(left['interval_score']),'이틀 전 구간점수':number(right['interval_score'])})
    return output


def series_figure(frame):
    if frame.region.nunique()!=1:raise ValueError('서로 다른 지역을 하나의 선으로 잇지 않습니다.')
    fig=go.Figure();calendar=pd.date_range(frame.date.min(),frame.date.max())
    for h,color,fill in [(1,'#277d79','rgba(39,125,121,.10)'),(2,'#8057ad','rgba(128,87,173,.10)')]:
        local=frame.loc[frame.horizon.eq(h)].set_index('date').reindex(calendar)
        name='전날 자료' if h==1 else '이틀 전 자료'
        fig.add_scatter(x=calendar,y=local.lower,mode='lines',line=dict(width=0),showlegend=False,name=name+' 하한')
        fig.add_scatter(x=calendar,y=local.upper,mode='lines',line=dict(width=0),fill='tonexty',fillcolor=fill,showlegend=False,name=name+' 범위')
        fig.add_scatter(x=calendar,y=local.predicted,mode='lines+markers',name=name,line=dict(color=color),marker=dict(size=3))
        if len(calendar)==1:
            fig.add_scatter(x=calendar,y=(local.lower+local.upper)/2,mode='markers',marker=dict(size=0),
                error_y=dict(type='data',array=(local.upper-local.lower)/2,color=color,visible=True),showlegend=False,name=name+' 범위')
    observed=frame.loc[frame.horizon.eq(1)].set_index('date').reindex(calendar)
    fig.add_scatter(x=calendar,y=observed.observed,mode='lines+markers',name='실제 관측',line=dict(color='#c87120'),marker=dict(size=4))
    fig.update_layout(height=150,margin=dict(t=4,b=2,l=5,r=5),yaxis_title='PM2.5 (µg/m³)',legend=dict(orientation='h',y=-.2))
    if len(calendar)==1:fig.update_xaxes(type='category')
    return fig


def basis(result,height=180):
    with st.container(height=height,border=False):
        st.dataframe(result['inputs'],height=118,hide_index=True,width='stretch')
        for limitation in result['limitations']:st.caption(limitation.replace('~','–'))


def render(result):
    from .verified_export_cache import forecast_bundle
    from .forecast_review_answer import change_caption,metric_value
    forecast_bundle(result);d=result['document'];f=d['focus']
    st.subheader('자료 시점에 따른 과거 예측 비교')
    st.caption(f"{d['region_name']} · {d['start']}~{d['end']} · {clock_label(d['input_clock'])} · {METHODS[f['reference']]} · {focus_label(f)} · 후향 비교")
    change_caption(d)
    for column,m in zip(st.columns(3),result['metrics']):column.metric(m['label'],metric_value(m),help=m['basis'])
    default='근거·계산시간' if d['display_intent']=='compute_cost' else '예측·관측' if f['view']=='series' else '질문 기준·고농도' if f['subset']!='all' else '입력 시점 비교'
    general,focused,series,evidence=st.tabs(['입력 시점 비교','질문 기준·고농도','예측·관측','근거·계산시간'],default=default,key='input_clock_tabs_'+result['seal'][:12])
    with general:
        st.caption(f"전체 유효 관측 {d['pairs']:,}쌍 / {d['distinct_dates']}날짜 · 같은 대상·같은 보정 규칙 · MAE·구간점수는 낮을수록 양호")
        rows=d['clock_scores'] if f['subset']=='all' else [s for s in d['scores'] if s['subset']=='all']
        st.dataframe(comparison_rows(rows,f['measure'] if f['subset']=='all' else 'error'),height=159,row_height=26,hide_index=True,width='stretch')
    with focused:
        chosen=next(s for s in d['focus_scores'] if s['model']==f['reference'])
        st.caption(f"질문 기준: {focus_label(f)} · {chosen['n']}지역·일 / {chosen['dates']}날짜 · 서로 다른 날짜 수와 함께 해석하세요.")
        if not chosen['n']:st.info('이 기준에 해당한 관측이 없습니다. 포함률을0% 또는100%로 대신 채점하지 않습니다.')
        else:st.dataframe(comparison_rows(d['clock_scores'],f['measure']),height=159,row_height=26,hide_index=True,width='stretch')
    with series:
        left,right=st.columns(2) if d['region']=='SEOUL25' else (st.container(),None)
        with left:model=st.selectbox('그래프의 예측 방법',list(METHODS),format_func=METHODS.get,index=list(METHODS).index(f['reference']),label_visibility='collapsed',key='input_clock_model_'+result['seal'][:12])
        data=pd.DataFrame([r for r in d['daily'] if r['model']==model]);data['date']=pd.to_datetime(data.date)
        if right is not None:
            from .planning_data import load_geography
            names={str(r.sgg_code):str(r.sgg_short_name) for r in load_geography().itertuples()}
            with right:region=st.selectbox('그래프 지역 · 위 점수는25구 전체',sorted(data.region.unique()),format_func=lambda r:'그래프 지역 · '+names.get(r,r),label_visibility='collapsed',key='input_clock_region_'+result['seal'][:12])
            data=data.loc[data.region.eq(region)]
        st.plotly_chart(series_figure(data),width='stretch',key='input_clock_series_'+result['seal'][:12])
    with evidence:
        with st.container(height=187,border=False):
            st.caption('입력 자료의 실제 공개 시각을 확인한 실시간 예보가 아닙니다. 계산시간은 준비된 모델·입력만의CPU 측정이며LLM·화면 대기를 포함하지 않습니다.')
            costs=[]
            for model,label in METHODS.items():
                values={r['horizon']:r for r in d['cost']['records'] if r['model']==model}
                costs.append({'방법':label,'전날 1건(ms)':round(values[1]['single_median_ms'],2),'이틀 전 1건(ms)':round(values[2]['single_median_ms'],2),
                    '전날 24건(ms)':round(values[1]['batch_median_ms'],2),'이틀 전 24건(ms)':round(values[2]['batch_median_ms'],2)})
            st.dataframe(costs,height=154,row_height=26,hide_index=True,width='stretch')
            for limitation in result['limitations']:st.caption(limitation.replace('~','–'))
