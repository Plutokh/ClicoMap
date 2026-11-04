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
        comparison_period=st.selectbox('비교 기간',['2026년 1~4월','2025년','2026년 5~10월 · 서울 잠정자료'],key='outlook_compare_period')
        comparison_view=st.selectbox('비교 관점',['오차·범위','고농도 경고']+(['계산비용'] if comparison_period=='2026년 5~10월 · 서울 잠정자료' else [])+['미세조정 검토','Timestral 입력 검토','경량 관측모형'],key='outlook_compare_view')
        comparison_season='2026_May_Oct'
        if comparison_period=='2026년 5~10월 · 서울 잠정자료':
            if comparison_view not in ('미세조정 검토','경량 관측모형','Timestral 입력 검토'):
                comparison_season=st.selectbox('서울 연구 구간',['2026_May_Oct','May','Summer','Autumn_partial'],
                    format_func=lambda k:{'2026_May_Oct':'5~10월 전체','May':'5월','Summer':'여름 · 6~8월','Autumn_partial':'가을 일부 · 9~10월'}[k],key='outlook_seoul_season')
            st.caption('이 선택은 비교표에만 적용됩니다. 과거 기상·가스를 추가한 서울25구 연구이며 기본 전망은 유지합니다.' if comparison_view in ('경량 관측모형','Timestral 입력 검토') else '이 선택은 비교표에만 적용됩니다. 잠정 관측·서울 25개 구의 기상 입력 없는 모형 연구이며, 기본 전망 모형은 교체하지 않았습니다.')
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
            st.caption(f'{target:%Y-%m-%d}의 유효 관측값은 이 검증 원장에 포함되지 않았습니다.')
    with models:
        render_comparison(comparison_period,comparison_view,comparison_season)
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


def load_pm_only_study(directory=None):
    directory=directory or REPOSITORY/'data/pm_only_seasons/2026-11-04'
    study=json.loads((directory/'study.json').read_text(encoding='utf-8'))
    if study['source_final_confirmed'] is not False or study['no_model_promotion'] is not True:
        raise ValueError('서울 잠정 관측 연구의 적용 범위를 확인하세요.')
    if sha256((directory/'paired_forecasts.parquet').read_bytes()).hexdigest()!=study['paired_forecasts_sha256']:
        raise ValueError('서울 연구 예측 원장이 변경되었습니다.')
    return study


def load_runtime_study():
    from clicomap.research_validation.forecast_runtime import load
    directory=REPOSITORY/'data/pm_only_seasons/2026-11-04'
    study_hash=sha256((directory/'study.json').read_bytes()).hexdigest()
    study=load_pm_only_study(directory)
    ledger=pd.read_parquet(directory/'paired_forecasts.parquet')
    return load(REPOSITORY/'data/forecast_runtime/2026-11-04',study_hash,ledger)


def _pm_only_comparison(perspective,season):
    study=load_pm_only_study();models=study['metrics'][season]
    names={'persistence':'전일 농도','weekly':'주간 반복','ewma':'지수평활','timestral_28m':'Timestral 28M','timestral_5m':'Timestral 5M',
        'persistence_timestral_28m':'전일 + 28M 범위','persistence_timestral_5m':'전일 + 5M 범위'}
    table=[];runtime=load_runtime_study() if perspective=='계산비용' else None
    for key,label in names.items():
        m=models[key];high=f"{m['high_hits']}/{m['high_n']}건"
        if runtime:
            if key not in runtime['result']['models']:continue
            cost=runtime['result']['models'][key];loads=cost['model_load_seconds']
            table.append({'후보':label,'평균 오차':round(m['mae'],2),'고농도 포함':high,
                '예측 중앙값(ms)':f"{cost['median_ms']:.3f}",'예측 P95(ms)':f"{cost['p95_ms']:.3f}",
                '모델 읽기(초)':f"{min(loads):.3f}–{max(loads):.3f}" if loads[0] is not None else '파일 없음'})
        elif perspective=='고농도 경고':
            table.append({'후보':label,'경고일 비중':f"{m['alert_share']:.1%}",'고농도일 경고 재현율':f"{m['alert_recall']:.1%}",
                '경고 정밀도':f"{m['alert_precision']:.1%}",'고농도 포함':high})
        else:
            table.append({'후보':label,'평균 오차':round(m['mae'],2),'고농도 편향':round(m['pooled_high_bias'],2),
                '전체 포함률':f"{m['coverage']:.1%}",'고농도 포함':high,'구간 점수':round(m['interval_score'],2)})
    st.dataframe(table,height=178,row_height=18,hide_index=True,width='stretch')
    m=models['persistence']
    note,details=st.columns([5,1])
    note.caption(f"서울 잠정 관측 {m['n']:,}짝의 성능 · 비용은 기간 공통24입력×216회(새 실행3회). LLM·자료 조회·화면 대기시간은 제외합니다." if runtime else f"서울 잠정 관측 {m['n']:,}짝 · 고농도(P80) {m['high_n']}건/{m['high_event_dates']}일로 근거가 희소합니다. 전국 기상 기반 모형과의 직접 비교가 아니며 기본 모형은 유지합니다.")
    with details.popover('연구 근거',width='stretch'):
        st.write('오차·구간 점수는 구별 평균, 전체 포함률은 구별 중앙값, 고농도 편향·포함 건수는 관측 건수 집계입니다. 공간상 여러 구의 같은 날 관측은 독립 사건이 아닙니다.')
        st.write('고농도일은 실제 관측이 지역별 2018–2023 학습 농도의 P80을 넘은 날입니다. 경고는 예측 상한이 같은 P80을 넘는 참고 기준이며 공식 경보가 아닙니다. 경고일 비중은 지역 평균, 경고 재현율·정밀도는 지역 중앙값입니다.')
        st.write(f"동일 4,593개 입력·CPU 6스레드·로딩 제외 각 1회: 5M {study['runs']['5m']['seconds']:.2f}초 / 28M {study['runs']['28m']['seconds']:.2f}초. 현재 화면 응답 시간이나 반복 측정 평균이 아닙니다.")
        if runtime:
            st.write('단일 질문 비용은 위 일괄 처리 시간과 별도로 측정했습니다. CPU 1대·Timestral 6스레드·다른 앱이 실행 중인 환경입니다. 예측 중앙값/P95는 준비된 과거 입력의 복사·예측·범위 생성까지 포함합니다. 결합 범위는 같은 Timestral 예측을 공유하며 중심 재배치의 추가 연산은 별도 측정하지 않았습니다.')
            cold=[]
            for key,label in [('timestral_28m','Timestral 28M'),('timestral_5m','Timestral 5M')]:
                c=runtime['result']['models'][key]
                cold.append({'후보':label,'라이브러리·입력 준비(초)':f"{min(c['dependency_setup_seconds']):.2f}–{max(c['dependency_setup_seconds']):.2f}",
                    '첫 예측(ms)':f"{min(c['first_forecast_ms']):.2f}–{max(c['first_forecast_ms']):.2f}",
                    '가중치 파일(MiB)':round(c['weights_bytes']/1024**2,1)})
            st.dataframe(cold,hide_index=True,width='stretch')
            st.caption('모델 읽기에는 라이브러리 준비를 포함하지 않습니다. 운영체제 파일 캐시는 비우지 않았으며 RAM·전력 소비량도 측정하지 않았습니다. 준비된 모델의 재사용 가능성을 보는 진단으로, 현재 앱은 보관된 예측을 표시합니다. 속도만으로 기본 모형을 바꾸지 않습니다.')
        st.write('확정 전 정수 일평균, 날짜별 유효 시간 미확보, 기상자료 미포함, 학습자료 중복·당시 제공 시각 미검증입니다. 농도 예측 범위를 정책의 건강편익 범위로 사용하지 않습니다.')
        directory=REPOSITORY/'data/pm_only_seasons/2026-11-04'
        bootstrap=json.loads((directory/'bootstrap.json').read_text(encoding='utf-8'))
        if bootstrap['forecast_sha256']!=study['paired_forecasts_sha256']:raise ValueError('재표집 원장이 다릅니다.')
        estimate=bootstrap['comparisons']['timestral_28m_minus_persistence']['mae']
        st.write(f"전체 기간의 Timestral 28M−전일 농도 평균오차 차이: {estimate['point']:.2f} µg/m³, 7일 블록 재표집 95% 차이 구간 {estimate['ci95'][0]:.2f}~{estimate['ci95'][1]:.2f}. 구간에0이 포함됩니다.")
        st.caption('모든 구가 같은 날짜를 함께 재표집한 결과입니다. 점수를 확인한 뒤 계산한 감도 진단으로, 새로운 모형 선정 검증이나 예측구간 보증이 아닙니다.')
        payload=dict(study=study,protocol=json.loads((directory/'protocol.json').read_text(encoding='utf-8')),bootstrap=bootstrap)
        if runtime:payload['compute_benchmark']=runtime
        st.download_button('서울 연구 근거 저장',json.dumps(payload,ensure_ascii=False,indent=2),'seoul-forecast-research.json','application/json',key='outlook_seoul_research_json',on_click='ignore')


def render_comparison(period='2026년 1~4월',perspective='오차·범위',season='2026_May_Oct'):
    path=REPOSITORY/'data/forecast_candidates/2026-11-03/comparison.json'
    if DataPaths.from_environment().data_root!=(REPOSITORY/'clicomap/data').resolve():
        st.info('이 자료 환경의 후보 비교 결과를 연결해 주세요.')
        return
    try:
        if perspective=='Timestral 입력 검토':
            from .covariate_comparison import render as render_covariates
            render_covariates({'2025년':'2025','2026년 1~4월':'2026_Jan_Apr','2026년 5~10월 · 서울 잠정자료':'2026_May_Oct'}[period])
            return
        if perspective=='경량 관측모형':
            from .observed_quantile_comparison import render as render_observed
            render_observed({'2025년':'2025','2026년 1~4월':'2026_Jan_Apr','2026년 5~10월 · 서울 잠정자료':'2026_May_Oct'}[period])
            return
        if perspective=='미세조정 검토':
            from .adaptation_comparison import render as render_adaptation
            render_adaptation({'2025년':'2025','2026년 1~4월':'2026_Jan_Apr','2026년 5~10월 · 서울 잠정자료':'2026_May_Oct'}[period])
            return
        if period=='2026년 5~10월 · 서울 잠정자료':
            _pm_only_comparison(perspective,season)
            return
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
