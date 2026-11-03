"""Next-day outlook, replayed from a selected observation date in the holdout."""
from hashlib import sha256
from io import BytesIO
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.paths import DataPaths, REPOSITORY
from .theme import style_fig


def load_outlook(paths):
    directory = (REPOSITORY/'data/timestral_hybrid/2026-11-03'
                 if paths.data_root==(REPOSITORY/'clicomap/data').resolve()
                 else paths.processed/'timestral_hybrid')
    evaluation = json.loads((directory/'evaluation.json').read_text(encoding='utf-8'))
    if (evaluation['protocol']['version']!='hybrid_pm25_holdout_v1' or evaluation['demo_eligible'] is not True
            or not all(evaluation['gates'][key] is True for key in ('unchanged_center','high_coverage','interval_score'))):
        raise ValueError('검증 결과를 확인하세요.')
    def verified_table(name):
        content=(directory/name).read_bytes()
        if sha256(content).hexdigest()!=evaluation['files'][name]:
            raise ValueError('평가 자료가 변경되었습니다.')
        return pd.read_parquet(BytesIO(content))
    return verified_table('forecast_days.parquet'),verified_table('observations.parquet'),evaluation


def render(regions, preferred_region=None):
    try:
        forecasts,observations,evaluation=load_outlook(DataPaths.from_environment())
    except (OSError,ValueError,KeyError,TypeError):
        st.warning('검증된 예측 자료를 열 수 없습니다. 자료가 연결된 뒤 다시 확인해 주세요.')
        return
    names={str(row['code']):row['name'] for row in regions}
    codes=sorted(forecasts.region.unique(),key=lambda code:names.get(code,code))
    default=preferred_region if preferred_region in codes else '11680'
    heading,settings,comparison_settings=st.columns([2,1,1])
    heading.subheader('내일 예상 농도와 범위')
    with settings.popover('지역·기준일 선택',width='stretch'):
        region=st.selectbox('지역',codes,index=codes.index(default) if default in codes else 0,
                              format_func=lambda code:names.get(code,code),key='outlook_region')
        local=forecasts.loc[forecasts.region.eq(region)].set_index('date').sort_index()
        day=pd.Timedelta(days=1)
        dates=(local.index-day).date[::-1].tolist()
        issue=pd.Timestamp(st.selectbox('관측 기준일',dates,format_func=lambda dt:dt.isoformat(),
                                           key='outlook_issue_'+region))
    with comparison_settings.popover('모델 비교 설정',width='stretch'):
        comparison_period=st.selectbox('검증 기간',['2026년 1~4월','2025년'],key='outlook_compare_period')
        comparison_view=st.selectbox('비교 관점',['오차·범위','고농도 경고'],key='outlook_compare_view')
    target=issue+day
    row=local.loc[target]
    st.caption(f"과거 재현 · {names.get(region,region)} · {issue:%Y-%m-%d} 관측 기준 → {target:%m월 %d일} 전망")
    point,interval,latest=st.columns([1,1.4,1])
    point.metric('내일 예상 농도',f'{row.center:.1f} µg/m³')
    interval.metric('내일 예상 범위 · 목표 90%',f'{row.hybrid_lower:.1f}–{row.hybrid_upper:.1f} µg/m³')
    latest.metric('기준일 관측',f'{row.previous:.1f} µg/m³')
    outlook,verification,models,basis=st.tabs(['전망','실제 관측 대조','모델 비교','검증 근거'])
    with outlook:
        calendar=pd.date_range(issue-pd.Timedelta(days=29),issue)
        history=observations.loc[observations.region.eq(region)].set_index('date').pm25.reindex(calendar)
        chart=go.Figure()
        chart.add_scatter(x=calendar,y=history,name='과거 30일 관측',mode='lines+markers',
                          line=dict(color='#277d79'),marker=dict(size=4),connectgaps=False)
        chart.add_scatter(x=[target],y=[row.center],name='내일 예상 · 범위',mode='markers',
                          marker=dict(size=11,color='#c87120',symbol='diamond'),
                          error_y=dict(type='data',symmetric=False,array=[row.hybrid_upper-row.center],
                                       arrayminus=[row.center-row.hybrid_lower],width=8,thickness=3))
        chart.update_layout(height=170,yaxis_title='PM2.5 (µg/m³)',margin=dict(t=8,b=10),
                            legend=dict(orientation='h',y=-.18))
        st.plotly_chart(style_fig(chart),width='stretch',key='outlook_history_chart')
    with verification:
        if pd.notna(row.observed):
            if st.checkbox('다음 날 실제 관측과 대조',key=f'outlook_verify_{region}_{target:%Y%m%d}'):
                inside=row.hybrid_lower<=row.observed<=row.hybrid_upper
                st.info(f'{target:%m월 %d일} 실제 관측은 {row.observed:.1f} µg/m³로 예상 범위 '+('안에' if inside else '밖에')+' 있었습니다.')
        else:
            st.caption(f'{target:%Y-%m-%d}의 유효 관측값은 보관 자료에 없습니다.')
    with models:
        render_comparison(comparison_period,comparison_view)
    overall=evaluation['by_period']['all']
    with basis:
        st.write(f"2026년 1~4월 {overall['hybrid']['regions']}개 시군구의 {overall['hybrid']['n']:,}개 지역·날짜로 확인했습니다.")
        table=[]
        for label,key in [('기존 범위','baseline'),('결합 범위','hybrid')]:
            values=overall[key]
            table.append({'방법':label,'전체 포함률':f"{values['coverage']:.1%}",'고농도일 포함률':f"{values['high_coverage']:.1%}",
                          '평균 폭 (µg/m³)':round(values['width'],2),'구간 점수 (낮을수록 양호)':round(values['interval_score'],2)})
        st.dataframe(table,hide_index=True,width='stretch')
        st.caption('고농도일은 지역별 2018~2023년 학습 농도의 상위 20% 기준을 넘은 날입니다. 포함률은 지역별 값의 중앙값입니다. '
                   '중심은 기존 모델, 범위는 Timestral의 직전 96일 관측 예측에서 계산했습니다. '
                   '당시 이용 가능 시각을 확인하지 못한 확정·잠정 관측과 기상 재분석을 사용한 과거 재현입니다.')


def render_comparison(period='2026년 1~4월',perspective='오차·범위'):
    path=REPOSITORY/'data/forecast_candidates/2026-11-03/comparison.json'
    if DataPaths.from_environment().data_root!=(REPOSITORY/'clicomap/data').resolve():
        st.info('이 자료 환경의 후보 비교 결과를 연결해 주세요.')
        return
    try:
        comparison=json.loads(path.read_text(encoding='utf-8'))
        names={'baseline':'기존 모델','ridge_timestral':'기존 + Timestral 범위','weekly':'주간 반복','ewma':'지수평활','boosted':'비선형 부스팅','boosted_timestral':'부스팅 + Timestral 범위'}
        quantile_path=REPOSITORY/'data/quantile_forecasts/2026-11-04/comparison.json'
        quantile=json.loads(quantile_path.read_text(encoding='utf-8')) if quantile_path.exists() else None
        detailed=quantile['models']['2025' if period=='2025년' else '2026_Jan_Apr'] if quantile else None
        if not detailed and (period=='2025년' or perspective=='고농도 경고'):
            st.info('선택한 기간·관점의 비교 자료가 아직 연결되지 않았습니다.')
            return
        if detailed and (period=='2025년' or perspective=='고농도 경고'):
            values_by_model=detailed
            names={k:names.get(k,{'boosted_conformal':'비선형 + 고정 잔차 범위','boosted_quantile':'비선형 + 분위수 범위'}[k] if k.startswith('boosted_') else k) for k in detailed}
        else:
            values_by_model=dict(comparison['models'])
            if detailed:
                values_by_model['boosted_quantile']=detailed['boosted_quantile']
                names['boosted_quantile']='비선형 + 분위수 범위'
        table=[]
        for key,label in names.items():
            values=values_by_model[key]
            if perspective=='고농도 경고':
                table.append({'후보':label,'경고일 비중':f"{values['alert_share']:.1%}",'고농도일 경고 재현율':f"{values['alert_recall']:.1%}",
                    '경고 정밀도':f"{values['alert_precision']:.1%}",'고농도 구간 포함률':f"{values['high_coverage']:.1%}"})
            else:
                table.append({'후보':label,'평균오차':round(values['mae'],2),'고농도 편향':round(values['high_bias'],2),
                    '전체 포함률':f"{values['coverage']:.1%}",'고농도 포함률':f"{values['high_coverage']:.1%}",'구간 점수':round(values['interval_score'],2)})
        size_path=REPOSITORY/'data/timestral_sizes/2026-11-04/comparison.json'
        if size_path.exists() and period!='2025년' and perspective=='오차·범위':
            sizes=json.loads(size_path.read_text(encoding='utf-8'))
            values=sizes['5m']
            base=comparison['models']['baseline']
            table.append({'후보':'기존 + Timestral 5M 범위','평균오차':round(base['mae'],2),'고농도 편향':round(base['high_bias'],2),
                '전체 포함률':f"{values['coverage']:.1%}",'고농도 포함률':f"{values['high_coverage']:.1%}",'구간 점수':round(values['interval_score'],2)})
        st.dataframe(table,height=194,row_height=20,hide_index=True,width='stretch')
        if perspective=='고농도 경고':
            st.caption(period+' 연구 비교 · 상한이 지역별 학습 P80을 넘으면 경고하는 참고 기준입니다. 공식 경보 기준이 아닙니다. '
                       '경고일 비중은 지역 평균, 정밀도·재현율·포함률은 지역 중앙값입니다.')
        elif period=='2025년':
            st.caption('2025년 88,914개 짝의 연구 비교 · 오차 µg/m³ · 분위수 후보는 2026년 고농도일 포함률 기준에 못 미쳐 기본 모델로 교체하지 않았습니다.')
        elif size_path.exists():
            st.caption(f"2026.1~4 연구 비교 · 오차 µg/m³ · 동일 29,875개 입력·CPU 6스레드·로딩 제외 각 1회: 5M {sizes['run_5m']['seconds']:.1f}초 / 28M {sizes['run_28m']['seconds']:.1f}초. "
                       '고농도일 포함률이 높은 28M을 현재 유지하며 새 기간 검증을 추가합니다.')
        else:st.caption('2026년 1~4월 연구 후보 비교 · 오차·편향 µg/m³ · 새 기간 검증을 추가합니다.')
    except (OSError,ValueError,KeyError,TypeError):
        st.info('모델 비교 자료를 준비하고 있습니다.')
