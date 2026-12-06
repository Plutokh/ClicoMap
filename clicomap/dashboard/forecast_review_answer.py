"""Compact comparison of frozen predictions with observed holdout dates."""
import pandas as pd
import plotly.graph_objects as go
import re
import streamlit as st

from clicomap.data_access.forecast_review import METHODS
from clicomap.planning.forecast_review_focus import label as criterion_label
from .theme import style_fig


def metric_value(metric):
    value,unit=metric['value'],metric['unit']
    if value is None:return '해당 관측 없음'
    if unit=='지역·일':return f'{value:,.0f} {unit}'
    if unit=='%':return f'{value:.1f}%'
    if unit.startswith('개 / '):return f"{value:.0f}/{unit.removeprefix('개 / ').removesuffix('개')} 지역·일"
    return f'{value:.2f} {unit}'


def change_caption(document):
    if review := document.get('calendar_review'):
        changed = ' ~ '.join(review['input_window'])
        earlier = review['previous_input_window']
        if earlier:
            changed = ' ~ '.join(earlier)+' → '+changed
        st.caption(f'달력상 마지막 관측일 · {changed} · 예보 발행 시각은 별도 확인')
    if comparison := document.get('threshold_review'):
        base,changed = comparison['base'],comparison['changed']
        st.caption(f"같은 관측 {comparison['valid_pairs']}건에서 {base['label']} {base['count']}건 → {changed['label']} {changed['count']}건")


def series_figure(data):
    """One municipality per chart; a one-day interval still has visible extent."""
    if data.region.nunique()!=1:raise ValueError('시계열 그래프는 구별로 표시합니다. 서로 다른 구를 한 선으로 잇지 않습니다.')
    data=data.sort_values('date');fig=go.Figure()
    fig.add_scatter(x=data.date,y=data.lower,name='하한',mode='lines',line=dict(width=0),showlegend=False)
    fig.add_scatter(x=data.date,y=data.upper,name='목표90% 범위',mode='lines',fill='tonexty',line=dict(width=0),fillcolor='rgba(39,125,121,.15)')
    if len(data)==1:
        fig.update_xaxes(type='category')
        fig.add_scatter(x=data.date,y=(data.lower+data.upper)/2,mode='markers',marker=dict(size=0),
            error_y=dict(type='data',array=(data.upper-data.lower)/2,visible=True,color='#277d79'),showlegend=False,name='범위 상·하한')
    fig.add_scatter(x=data.date,y=data.predicted,name='예측',mode='lines+markers',line=dict(color='#277d79'),marker=dict(size=3))
    fig.add_scatter(x=data.date,y=data.observed,name='실제 관측',mode='lines+markers',line=dict(color='#c87120'),marker=dict(size=3))
    if 'selected' in data and not data.selected.all() and data.selected.any():
        chosen=data.loc[data.selected]
        fig.add_scatter(x=chosen.date,y=chosen.observed,name='질문 기준에 해당한 관측',mode='markers',marker=dict(color='#af3f2c',size=7,symbol='diamond'))
    fig.update_xaxes(automargin=True)
    fig.update_layout(height=240,margin=dict(t=62,b=34),yaxis_title='PM2.5 (µg/m³)',
                      legend=dict(orientation='h',y=1.02,yanchor='bottom'))
    return fig


def basis(result,height=180):
    if result['document'].get('version')=='question_forecast_review_v4':
        from .regional_forecast_answer import basis as regional_basis
        return regional_basis(result,height)
    if result['document'].get('version')=='question_forecast_review_v3':
        from .forecast_input_clock_answer import basis as clock_basis
        return clock_basis(result,height)
    with st.container(height=height,border=False):
        if not result['document'].get('focus'):st.caption('보관된 이전 요약 형식입니다. 새 질문 방식으로 보려면 아래 대화창에서 “같은 조건으로 다시 검토해줘”라고 말씀해 주세요.')
        else:st.caption('기준을 따로 말하지 않은 고농도는35µg/m³ 초과로 검토합니다. 원하면 숫자·초과/이상 방향·P80 기준·예측 방법을 대화로 바꿀 수 있습니다.')
        st.dataframe(result['inputs'],height=138,hide_index=True,width='stretch')
        st.caption('오차·구간 점수는 낮을수록 양호합니다. 목표90% 범위도 실제 포함률은 다를 수 있습니다. 유효 쌍이 없는 지역·일 '+f"{result['document']['missing_pairs']:,}"+'개는 제외했습니다.')
        for text in result['limitations']:st.caption(text.replace('~','–'))


def render(result, *, actions=None, open_conditions=None):
    if result['document'].get('version')=='question_forecast_review_v4':
        from .regional_forecast_answer import render as regional_render
        if actions:
            actions()
        return regional_render(result)
    if result['document'].get('version')=='question_forecast_review_v3':
        from .forecast_input_clock_answer import render as clock_render
        if actions:
            actions()
        return clock_render(result)
    from .verified_export_cache import forecast_bundle
    forecast_bundle(result);d=result['document']
    st.subheader('학습 밖 기간의 예측·관측 검토')
    focus=d.get('focus')
    criterion=(' · '+criterion_label(focus)+' · '+METHODS[focus['reference']]) if focus else ''
    st.caption(f"{d['region_name']} · {d['start']}–{d['end']}{criterion} · 보관 예측과 실제 관측의 비교")
    change_caption(d)
    score = next((item for item in d.get('focus_scores',()) if focus and item['model']==focus['reference']), None)
    series_first = bool(focus and focus['view']=='series')
    a,b,c=st.columns(3)
    if focus:
        for col,m in zip((a,b,c),result['metrics']):
            label, value = m['label'], metric_value(m)
            if label=='실제 관측 포함률':
                label = '예측 범위에 든 관측'
                if score and score['n']:
                    value = f"{score['n']:,}건 중 {score['hits']:,}건"
            col.metric(label,value,help=m['basis'])
    else:
        a.metric('유효 예측·관측 쌍',f"{d['pairs']:,} 지역·일")
        base=next(x for x in d['scores'] if x['model']=='hybrid_cqr' and x['subset']=='all')
        b.metric('기존 보정 평균오차',f"{base['mae']:.2f} µg/m³")
    question=result['adapter_request']['question'];high_first=bool(re.search(r'고농도|과소|급상승',question))
    if high_first and not focus:
        event=next(x for x in d['scores'] if x['model']=='hybrid_cqr' and x['subset']=='35')
        c.metric('고농도 관측의 예측 범위 포함',f"{event['hits']}/{event['n']} 지역·일" if event['n'] else '해당 관측 없음',help='실제로 35µg/m³를 초과한 날 중에서 관측 농도가 기존 보정 예측의 하한과 상한 사이에 든 비율입니다.')
    elif not focus:c.metric('예측 범위에 들어온 관측',f"{base['coverage']:.1%}")
    st.caption('포함률은 관측 농도가 예측 하한–상한 사이에 든 비율입니다. 당시 발행 예보의 고농도 적중·미탐을 확인하려면 발행 기록이 필요합니다.')
    if actions:
        actions()
    default={'series':'예측·관측','high':'고농도·급상승','summary':'모델별 오차'}[focus['view']] if focus else '고농도·급상승' if high_first else '예측·관측' if re.search(r'그래프|시계열|날짜별|일별',question) else '모델별 오차'
    general,high,series,limits=st.tabs(['모델별 오차','고농도·급상승','예측·관측','학습 경계·한계'],default=default,key='forecast_review_tabs_'+result['seal'][:12])
    def number(v):return None if v is None else round(v,2)
    with general:
        rows=[{'방법':x['label'],'평균절대오차':number(x['mae']),'제곱근평균오차':number(x['rmse']),
            '범위포함':f"{x['hits']}/{x['n']}",'평균폭':number(x['width']),'구간점수':number(x['interval_score'])} for x in d['scores'] if x['subset']=='all']
        if focus and focus['measure'] in ('underprediction','overprediction','bias') and focus['subset']=='all':
            for row,stat in zip(rows,(x for x in d['scores'] if x['subset']=='all')):
                row['평균편향']=number(stat['bias']);row['과소예측비율']=f"{stat['under_rate']:.1%}"
                row['과대예측비율']=f"{next(x['over_rate'] for x in d['focus_scores'] if x['model']==stat['model']):.1%}"
        st.dataframe(rows,height=184,row_height=16 if focus else 22,hide_index=True,width='stretch',
            column_config={'방법':st.column_config.TextColumn(f"방법 · 전체 관측 {d['pairs']:,}개",help='이 탭은 전체 유효 관측의 오차입니다. 질문한 농도 기준의 표는 고농도·급상승 탭에서 확인합니다.'),
                '평균절대오차':st.column_config.NumberColumn('평균절대오차 ↓',format='%.2f'),
                '제곱근평균오차':st.column_config.NumberColumn('제곱근평균오차 ↓',format='%.2f'),
                '평균폭':st.column_config.NumberColumn(format='%.2f'),'구간점수':st.column_config.NumberColumn('구간점수 ↓',format='%.2f',help='낮을수록 양호합니다. 지나치게 넓은 범위와 실제 관측을 놓친 범위를 함께 평가합니다.')})
    with high:
        labels={'35':'관측35µg/m³ 초과','P80':'과거 지역P80 초과','onset35':'35 초과 급상승'}
        if focus:subset='requested'
        else:subset=st.segmented_control('표에서 볼 관측 기준',list(labels),format_func=labels.get,default='35',key='forecast_review_subset',label_visibility='collapsed') or '35'
        rows=[]
        source=d['focus_scores'] if subset=='requested' else [x for x in d['scores'] if x['subset']==subset]
        for x in source:
            rows.append({'방법':x['label'],'사례/날짜':f"{x['n']}/{x['dates']}",'평균편향':number(x['bias']),
                '과소예측비율':'사례 없음' if x['under_rate'] is None else f"{x['under_rate']:.1%}",'범위포함':f"{x['hits']}/{x['n']}",'구간점수':number(x['interval_score'])})
        if any(x['사례/날짜']!='0/0' for x in rows):
            st.dataframe(rows,height=184 if focus else 150,row_height=16,hide_index=True,width='stretch',column_config={
                '평균편향':st.column_config.NumberColumn('평균편향 · 음수=과소',format='%.2f'),
                '사례/날짜':st.column_config.TextColumn(help='지역·일 개수/서로 다른 날짜 수입니다. 같은 날짜의 여러 구는 독립 사건이 아닙니다.'),
                '구간점수':st.column_config.NumberColumn(format='%.2f',help='낮을수록 양호합니다. 표의 채점 조건은 상단에 표시한 관측 기준입니다. 공식 발령 판단이 아닙니다.')})
        else:st.info('선택한 기간에 요청한 관측 기준에 해당하는 자료가 없습니다. 오차·포함률을0점 또는100%로 채점하지 않습니다.')
    with series:
        methods={x['model']:x['label'] for x in d['scores']}
        menu,area=st.columns([1,1]) if d['region']=='SEOUL25' else (st.container(),None)
        with menu:
            model=st.selectbox('표시 방법',list(methods),format_func=methods.get,index=list(methods).index(focus['reference']) if focus else 1,key='forecast_review_method'+(result['seal'][:12] if focus else ''),label_visibility='collapsed')
        data=pd.DataFrame([x for x in d['daily'] if x['model']==model])
        if area is not None:
            from .planning_data import load_geography
            geo=load_geography();names={str(r.sgg_code):str(r.sgg_short_name) for r in geo.itertuples()}
            with area:
                region=st.selectbox('그래프에 표시할 구 · 위 점수는25구 전체 집계',sorted(data.region.unique()),format_func=lambda code:'그래프 지역 · '+names.get(code,code),
                    key='forecast_review_graph_region'+result['seal'][:12],label_visibility='collapsed')
            data=data.loc[data.region.eq(region)]
        picked = data.loc[data['selected']] if 'selected' in data else data
        table_first = series_first and 'selected' in data and len(picked)<=10
        if not table_first:
            st.plotly_chart(style_fig(series_figure(data)),width='stretch',key='forecast_review_series')
        st.caption('질문 기준에 해당한 날짜 · PM2.5 (µg/m³)' if 'selected' in data else '대상일별 예측·관측 · PM2.5 (µg/m³)')
        if picked.empty:
            st.caption('질문 기준에 해당한 날짜가 없습니다.')
        else:
            table = picked[['date','observed','predicted','lower','upper']].rename(columns={
                'date':'대상일','observed':'실제 관측','predicted':'중심 예측','lower':'예측 하한','upper':'예측 상한'})
            if len(table)<=10:
                st.table(table.round(2).set_index('대상일'))
            else:
                st.dataframe(table.round(2),hide_index=True,width='stretch',height=220)
        if table_first:
            with st.expander('조회 기간 전체 시계열'):
                st.plotly_chart(style_fig(series_figure(data)),width='stretch',key='forecast_review_series')
    with limits:
        if open_conditions:
            st.button('학습 범위와 자료 한계 확인',on_click=open_conditions,key='cw_forecast_basis')
        else:
            basis(result)
