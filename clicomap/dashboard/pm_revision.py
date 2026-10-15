"""Optional evidence for the PM replay revision; no extra default dashboard cards."""
from .evidence_notes import caption as evidence_caption
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.replay_revision import ROOT,revisions
from . import theme

LABELS={'pm25':'PM2.5','wind_speed_mean_ms':'풍속','pblh_m':'혼합 높이','precipitation_mm':'강수',
    'temperature_2m_c':'기온','dewpoint_temperature_2m_c':'이슬점','neighbor_pm25':'주변 PM2.5',
    'no2_ppb':'NO₂','co_ppm':'CO','o3_ppb':'O₃','late_pm25':'늦은 6시간 PM2.5',
    'early_pm25':'초반 6시간 PM2.5','max_hour_pm25':'하루 최대 PM2.5',
    'intraday_change':'늦은−초반 PM2.5','dewpoint_depression_c':'기온−이슬점','u10_ms':'동서 바람','v10_ms':'남북 바람'}
MODELS={'baseline':'기존 일별 모형','daily_hgb':'일별 입력·비선형',
    'momentum_hgb':'전날 시간대별 추세 추가','extended_hgb':'가스·주변·시차 추가',
    'extended_hgb_deeper':'확장 비선형 후보','local_ridge':'지역별 규제 회귀',
    'pooled_poisson':'v4 참고 구조·확장 입력','late_persistence':'전날 늦은 농도 유지 참고',
    'revision':'이전 기간에서 선택한 보완 결과'}
GROUPS={'all':'전체 비교일','high_training_p80':'학습기간 상위20% 경계 초과',
    'old_large_error':'기존 오차범위 밖(사후 진단)','winter':'겨울','summer':'여름'}


@st.cache_data(max_entries=12,show_spinner=False)
def _tables(dependencies,region):
    filters=[('region','==',region)]
    metrics=pd.read_csv(ROOT/'metrics.csv',dtype={'region':str})
    return dict(metrics=metrics.loc[metrics.region.eq(region)],
        associations=pd.read_parquet(ROOT/'associations.parquet',filters=filters),
        conditional=pd.read_parquet(ROOT/'conditional_lags.parquet',filters=filters),
        contrasts=pd.read_csv(ROOT/'error_contrasts.csv'))


def render_analysis(region,source,event_date=None):
    with st.expander('모델 오차 분석·상관·시간차·개선 전후 근거',expanded=False):
        tables=_tables(revisions(DataPaths.from_environment().data_root),region)
        metrics=tables['metrics'];years=sorted(metrics.test_year.unique(),reverse=True)
        if not years:
            st.info('이 지역은 시간 분리 평가에 필요한 기록이 부족합니다. 원래 관측 재생은 유지합니다.')
            return
        desired=int(event_date[:4]) if event_date else 2025
        year=st.selectbox('평가연도',years,index=years.index(desired) if desired in years else 0,key='pw_history_revision_year')
        evidence_caption('동일 지역·날짜·하루 앞 예측을 비교합니다. 이전 상반기에서 후보를 선택하고 하반기로 범위를 보정했습니다. 이미 검토한 과거 자료를 재사용한 평가이며, 당시 실제 발행한 예보나 정책 인과효과의 검증이 아닙니다.')
        performance,relationships,evidence=st.tabs(['개선 전후','상관·시간차','오차 신호·출처'])
        with performance:
            local=metrics.loc[metrics.test_year.eq(year)]
            comparison=local.loc[local.model.isin(['baseline','revision'])]
            table=comparison.pivot(index='group',columns='model',values='mae').rename(columns={'baseline':'기존 MAE','revision':'보완 MAE'})
            table['비교일수']=comparison.loc[comparison.model.eq('baseline')].set_index('group').n
            table.index=table.index.map(GROUPS)
            st.dataframe(table.round(3),width='stretch')
            evidence_caption('단위 µg/m³. 고농도 경계는 과거 학습기간의 80백분위입니다. 기존 오차범위 밖의 날짜는 기존 오차를 보고 골랐으므로 새 독립 평가집단이 아닙니다.')
            all_rows=comparison.loc[comparison.group.eq('all')].set_index('model')
            if len(all_rows)==2:
                st.write(f'이 지역 전체 평가일 RMSE: {all_rows.loc["baseline","rmse"]:.3f} → {all_rows.loc["revision","rmse"]:.3f} µg/m³. '
                    f'명목 90% 범위의 실제 포함률: {all_rows.loc["baseline","coverage"]:.1%} → {all_rows.loc["revision","coverage"]:.1%}.')
            fold=next((f for f in source['selections'] if f['region']==region and f['test_year']==year),None)
            if fold and fold.get('eligible'):
                evidence_caption('이전 기간에서 선택한 결과: '+MODELS.get(fold['selected_model'],fold['selected_model'])+
                    f' · 선택 {year-1}년 상반기 {fold["validation_days"]}일 · 잔차 보정 {fold["calibration_days"]}일')
            ablation=local.loc[local.group.eq('all')&local.model.isin(['daily_hgb','momentum_hgb','extended_hgb'])].set_index('model').reindex(['daily_hgb','momentum_hgb','extended_hgb'])
            st.markdown('**추가 입력군의 같은 사양 비교**')
            st.dataframe(ablation[['mae','rmse','n']].rename(index=MODELS,columns={'mae':'MAE','rmse':'RMSE','n':'비교일수'}).round(3),width='stretch')
            evidence_caption('위 세 후보는 같은 비선형 학습 사양을 사용합니다. 가스·주변·시차 묶음은 함께 추가했으므로 각 물질의 독립 기여율로 나눌 수 없습니다. 기존 선형 모형과의 차이에는 학습 방식과 지역 공동 학습의 차이도 포함됩니다.')
            extra=local.loc[local.group.eq('all')&local.model.isin(['local_ridge','pooled_poisson','late_persistence'])].set_index('model')
            if not extra.empty:
                st.dataframe(extra[['mae','rmse','n']].rename(index=MODELS,columns={'mae':'MAE','rmse':'RMSE','n':'비교일수'}).round(3),width='stretch')
                evidence_caption('추가 후보도 이전 상반기에서만 선택합니다. v4 참고 구조는 보관된 v4 파일 자체의 예측과 다르며, 같은 시간 분할·이번 확장 입력으로 다시 학습했습니다. 지역 규제 회귀의 강도도 이전 상반기로 선택했습니다. 늦은 농도 유지 참고는 해당 구간 결측 시 기존 일별 추정으로 돌아갑니다.')
            evidence_caption('지역 회귀의 입력 결측은 학습기간 중앙값으로 대체합니다. 학습기간 전체가 결측인 입력은 계수 0으로 실질적으로 미사용합니다. 트리 후보는 학습한 결측 분기를 이용합니다. 대상일·전일 PM2.5 결측은 비교에서 제외합니다.')
            national=next((s for s in source['summaries'] if s['test_year']==year),None)
            if national:
                evidence_caption(f'전국 참고: {national["region_count"]}개 지역 동일 가중 MAE {national["old_mae"]:.3f} → {national["new_mae"]:.3f} µg/m³ '
                    f'· 같은 {national["paired_days"]:,} 지역·일 · 개선 {national["better_regions"]}, 악화 {national["worse_regions"]}, 동일 {national["equal_regions"]}곳')
            reference=source.get('archived_v4_reference')
            if reference and year==2025:
                with st.expander('별도 보관 v4 참고 모형도 함께 비교'):
                    values=reference['equal_region_mae']
                    st.dataframe(pd.DataFrame({'모형':['기존 일별 모형','이번 보완 결과','보관 v4 참고 모형'],
                        '같은 날짜 MAE':[values['old_error'],values['revision_error'],values['v4_error']]}).round(3),hide_index=True,width='stretch')
                    evidence_caption(f'동일 {reference["paired_days"]:,} 지역·일의 추가 대조입니다. v4의 학습·선택·보정 절차가 다르므로 시차 정보만의 통제 실험이 아닙니다. 이번 후보를 프로젝트 전체의 최상위 모형으로 부르지 않습니다.')
        with relationships:
            associations=tables['associations']
            fields=source['relation_analysis']['fields']
            evidence_caption('2018~2023년 관측 입력의 관계입니다. 각 지역을 따로 계산하고 계절·추세·요일을 보정합니다. 시차 k는 X(t−k)와 Y(t)의 관계이며, 가장 큰 상관의 k가 인과적 지연을 뜻하지 않습니다.')
            matrix=associations.loc[associations.method.eq('calendar_adjusted')&associations.lag_days.eq(0)]
            pivot=matrix.pivot(index='predictor',columns='target',values='correlation').reindex(index=fields,columns=fields)
            counts=matrix.pivot(index='predictor',columns='target',values='n').reindex(index=fields,columns=fields)
            labels=[LABELS.get(f,f) for f in fields]
            fig=go.Figure(go.Heatmap(z=pivot.to_numpy(),x=labels,y=labels,zmin=-1,zmax=1,
                colorscale='RdBu',reversescale=True,customdata=counts.to_numpy(),hovertemplate='%{y} × %{x}<br>r=%{z:.3f}<br>유효 %{customdata}쌍<extra></extra>'))
            fig.update_layout(height=590,margin=dict(l=120,b=125,t=30),title='달력 보정 후 같은 날 입력 상관',xaxis_tickangle=-45)
            st.plotly_chart(theme.style_fig(fig),width='stretch',key='pw_history_revision_matrix')
            left,right=st.columns(2)
            x=left.selectbox('선행 변수 X',fields,index=fields.index('late_pm25'),format_func=lambda v:LABELS.get(v,v),key='pw_history_revision_x')
            y=right.selectbox('이후 변수 Y',fields,index=fields.index('pm25'),format_func=lambda v:LABELS.get(v,v),key='pw_history_revision_y')
            curve=go.Figure()
            for method,label,color in [('calendar_adjusted','달력 보정','#176e87'),('daily_difference','전일 차분','#bd7c30')]:
                rows=associations.loc[associations.method.eq(method)&associations.predictor.eq(x)&associations.target.eq(y)].sort_values('lag_days')
                curve.add_trace(go.Scatter(x=rows.lag_days,y=rows.correlation,mode='lines+markers',name=label,
                    line=dict(color=color),customdata=rows.n,connectgaps=False,hovertemplate='시차 %{x}일<br>r=%{y:.3f}<br>유효 %{customdata}쌍<extra></extra>'))
            curve.update_layout(height=340,xaxis_title='달력 시차 (일)',yaxis_title='상관계수',yaxis_range=[-1,1],xaxis_dtick=1,legend_orientation='h')
            st.plotly_chart(theme.style_fig(curve),width='stretch',key='pw_history_revision_lags')
            conditional=tables['conditional'].loc[lambda f:f.predictor.eq(x)]
            st.markdown('**다른 입력을 함께 통제한 PM2.5 관계**')
            evidence_caption('결과 대상은 위 Y 선택과 관계없이 PM2.5입니다. 3–4일·5–7일 묶음은 해당 날 모두 유효한 평균입니다. 기온−이슬점과 늦은−초반 농도처럼 정확히 중복되는 파생값은 이 선형식에서 제외합니다. 95% 범위는 달력 14일 HAC 근사이며 다중 비교 보정·물리적 기여율이 아닙니다.')
            if conditional.empty:st.info('선택 변수의 식별 가능한 조건부 계수를 제공하지 못했습니다. 자료량 부족·중복 설계 여부는 출처 기록에 남겼습니다.')
            else:
                st.dataframe(conditional[['lag_block','coefficient','low_95','high_95','n','predictor_unit']].rename(columns={
                    'lag_block':'과거일 묶음','coefficient':'조건부 계수','low_95':'95% 하한','high_95':'95% 상한','n':'완전한 날짜 수','predictor_unit':'X 단위'}).round(4),hide_index=True,width='stretch')
        with evidence:
            contrast=tables['contrasts'].loc[lambda f:f.test_year.eq(year)].copy()
            contrast['구분']=contrast.old_large_error.map({True:'기존 큰 오차',False:'그 외'})
            st.dataframe(contrast[['label','구분','availability','flag_rate','valid_region_days']].rename(columns={
                'label':'신호','availability':'사용 시점','flag_rate':'과거 상위10% 경계 초과 비율','valid_region_days':'유효 지역·일'}),hide_index=True,width='stretch')
            evidence_caption('전국의 기술적 동반 변화 점검입니다. 큰 오차는 이전 보정기간의 절대 잔차 90% 경계 초과로 정의합니다. 당일 실제 풍속·혼합 높이 변화는 사후 설명에만 사용하고 예측 입력에는 넣지 않았습니다. 동반 비율이 높다는 사실만으로 원인을 확정하지 않습니다.')
            evidence_caption('황사·국외 유입·입자 성분·실제 정책 준수·예측 당시 이용 가능한 다음 날 기상은 이번 자료로 분리하지 못했습니다. 화재 지표의 기존 별도 실험과 이 재생 모형의 성능을 혼동하지 않습니다.')
            st.download_button('이 지역의 상관·시차 원장 (CSV)',tables['associations'].to_csv(index=False).encode('utf-8-sig'),
                file_name=f'clicomap-pm-relations-{region}.csv',key='pw_history_revision_associations')
            st.download_button('이 지역의 개선 전후 평가 (CSV)',metrics.to_csv(index=False).encode('utf-8-sig'),
                file_name=f'clicomap-pm-comparison-{region}.csv',key='pw_history_revision_metrics')
            for reference in source.get('references',[]):st.markdown(f'[{reference["title"]}]({reference["url"]})')
            with st.expander('출처·후보 선택·시간 분리 기록'):
                st.json(dict(protocol=source['protocol'],input_hashes=source['input_hashes'],
                    source_code_sha256=source['source_code_sha256'],relation_analysis=source['relation_analysis'],
                    refinement=source.get('refinement'),
                    selections=[f for f in source['selections'] if f['region']==region],limitations=source['limitations']),expanded=False)
