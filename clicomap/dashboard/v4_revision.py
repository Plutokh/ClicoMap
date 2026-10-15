"""Matched v4 results and explicit limits next to the historical replay."""
import pandas as pd
import streamlit as st
from clicomap.data_access.v4_replay import ROOT,revisions,load_diagnostics
from clicomap.data_access.paths import DataPaths
from .evidence_notes import caption

GROUPS={'all':'전체','high_35':'고농도 ≥35','abrupt_10':'전일 대비 ≥10 상승','high_abrupt':'고농도·급등 동시',
    'high_training_p80':'학습 상위20% 경계 초과','winter':'겨울','summer':'여름'}


@st.cache_data(max_entries=6,show_spinner=False)
def _tables(dependencies,region):
    national=pd.read_csv(ROOT/'metrics.csv')
    regional=pd.read_csv(ROOT/'regional_metrics.csv',dtype={'sgg_code':str})
    return national,regional.loc[regional.sgg_code.eq(region)],pd.read_csv(ROOT/'development_metrics.csv')


def render_analysis(region,source,event_date=None):
    panel=st.expander('v4 동일 조건 비교·고농도 오차·예측 범위',expanded=False,key='pw_v4_analysis_open',on_change='rerun')
    if not panel.open:return
    with panel:
        _render_new_holdout(region)
        national,local,development=_tables(revisions(DataPaths.from_environment().data_root),region)
        years=sorted(local.test_year.unique(),reverse=True)
        year=st.selectbox('v4 비교연도',years,key='pw_v4_year')
        caption('동결 v4와 같은 6년 학습기간·대상 날짜·당일 확정 기상으로 비교합니다. 2024는 개발자료이며 2025도 이미 열람한 과거 자료입니다. 당시 발행한 예보와 정책 효과 검증은 아닙니다.')
        rows=local.loc[local.test_year.eq(year)&local.group.isin(['all','high_35','abrupt_10','high_abrupt'])]
        table=rows.pivot(index='group',columns='model',values='mae').rename(columns={'v4':'v4 MAE','selected':'보완 MAE'})
        table['비교일']=rows.loc[rows.model.eq('v4')].set_index('group').n
        table.index=table.index.map(GROUPS);st.dataframe(table.round(3),width='stretch')
        caption('최종 채택은 기존 55개 입력의 학습 구조 보강입니다. 시차 입력 후보와 잔차 중앙값 보정은 개발 점수가 더 나빠 채택하지 않았습니다. 고농도·급등 구간은 실제 농도를 본 뒤 구분한 평가집단입니다.')
        st.markdown('**같은 범위 보정끼리의 전국 대조**')
        comparison=national.loc[national.test_year.eq(year)&national.model.isin(['v4','selected'])&national.group.isin(['all','high_35','abrupt_10','high_abrupt'])&national.interval_method.eq('context')].copy()
        comparison['구간']=comparison.group.map(GROUPS);comparison['모형']=comparison.model.map({'v4':'동결 v4','selected':'보완'})
        comparison['실제 포함률 (%)']=comparison.coverage*100
        st.dataframe(comparison[['구간','모형','n','mae','실제 포함률 (%)','mean_width','interval_score']].rename(columns={
            'n':'지역·일','mae':'MAE','mean_width':'평균 범위 폭','interval_score':'범위 점수(낮을수록 좋음)'}).round(3),hide_index=True,width='stretch')
        st.warning('고농도·급등일은 90% 범위 목표에 크게 미달합니다. 표시 범위를 충분히 검증된 안전 범위로 해석하지 마세요.')
        signals,uncertainty,diagnostic_source=load_diagnostics()
        st.markdown('**개선 폭의 불확실성·큰 오차 구간의 동반 신호**')
        bounds=uncertainty.loc[uncertainty.block_days.eq(14)].copy();bounds['group']=bounds.group.map(GROUPS)
        st.dataframe(bounds[['group','delta_mae','low_95','high_95']].rename(columns={'group':'구간','delta_mae':'보완−v4 MAE',
            'low_95':'95% 하한','high_95':'95% 상한'}).round(4),hide_index=True,width='stretch')
        caption('전국 동일 날짜를 함께 묶은 14일 블록 재표본화 결과입니다. 이번 개선 차이의 95% 범위는 0을 포함하므로 확실한 개선으로 단정하지 않습니다. 7일·28일 민감도도 원장에 보존했습니다.')
        contrast=signals.pivot(index=['label','availability'],columns='outside_v4_range',values='flag_rate')
        contrast.columns=['v4 범위 안','v4 범위 밖'];st.dataframe((contrast*100).round(1),width='stretch')
        for note in diagnostic_source['limitations']:st.markdown('- '+note)
        caption('범위는 이전 날짜까지의 외부 평가 잔차로 매일 갱신합니다. 같은 날의 모든 지역을 먼저 예측한 뒤 그날의 실측을 보정에 넣습니다. 범위 점수는 폭과 범위 밖 오차를 함께 평가하므로 넓히기만 한 개선을 구분합니다.')
        with st.expander('시차 변수·학습 구조 대조 실험과 출처'):
            st.dataframe(development.loc[development.group.eq('all')].round(4),hide_index=True,width='stretch')
            for line in source['limitations']:st.markdown('- '+line)
            st.json(dict(selected=source['point_stage']['selected'],development_selection=source['point_stage']['development_selection'],
                correction_choices=source['correction_choices'],protocol=source['method']),expanded=False)
        st.download_button('v4 개선 전후·예측 범위 평가 CSV',comparison.to_csv(index=False).encode('utf-8-sig'),
            file_name='clicomap-v4-comparison.csv',key='pw_v4_metrics_csv')
        # Existing relationships use a separately frozen 2018–2023 analysis.
        from clicomap.data_access.replay_revision import load_bundle as load_relationships
        relation_panel=st.expander('관측 입력의 상관·시간차 탐색(별도 2018~2023 자료)',key='pw_v4_relations_open',on_change='rerun')
        if not relation_panel.open:return
        with relation_panel:
            caption('아래 탐색은 이전 관측 관계 분석을 재사용합니다. v4 보완의 효과 기여율과 구분합니다.')
            from .pm_revision import render_analysis as render_relationships
            render_relationships(region,load_relationships(DataPaths.from_environment().data_root),event_date)


@st.cache_data(max_entries=4,show_spinner=False)
def _spring_tables(receipt_revision):
    from clicomap.data_access.v4_spring import load_tables
    return load_tables()


def _render_new_holdout(region):
    from clicomap.data_access.v4_spring import ROOT as SPRING_ROOT
    from clicomap.utils.file_revision import file_revision
    try:
        national,regional,uncertainty,meta=_spring_tables(file_revision(SPRING_ROOT/'evaluation.json'))
    except (OSError,ValueError,KeyError):return
    st.markdown('**새로 확보한 기간: 2026년 3~4월**')
    all_rows=national.loc[national.group.eq('all')].set_index('model')
    before,after=all_rows.loc['v4'],all_rows.loc['revision']
    st.markdown(f'전체 MAE **{before.mae:.3f} → {after.mae:.3f} µg/m³** · '
        f'동일 {meta["eligible_region_days"]:,}개 지역·일 비교')
    caption('- 봄 농도 값을 열람하기 전에 고정한 기존 v4·보완 모형을 그대로 비교했습니다. 두 모형의 학습기간은 2019~2024년입니다.\n\n'
        '- 61일·250지역 중 관측이 유효한 같은 날만 평가했습니다. 실제 같은 날 ERA5를 쓴 과거 재현이며 운영 예보·정책효과 검증은 아닙니다.\n\n'
        '- 전체 오차 차이의 14일 블록 95% 범위는 0 아래입니다. 고농도·급등 집단은 0을 포함하며 두 달 결과를 모든 계절로 일반화하지 않습니다.')
    rows=national.copy();rows['구간']=rows.group.map(GROUPS);rows['모형']=rows.model.map({'v4':'동결 v4','revision':'보완'})
    rows['실제 포함률 (%)']=rows.coverage*100
    st.dataframe(rows[['구간','모형','n','mae','실제 포함률 (%)','mean_width','interval_score']].rename(columns={
        'n':'지역·일','mae':'MAE','mean_width':'평균 범위 폭','interval_score':'범위 점수'}).round(3),hide_index=True,width='stretch')
    caption('- 보완 모형의 전체 범위 포함률은 83.6%, 고농도·급등 동시 구간은 53.8%입니다. 90% 목표를 충족하지 못했습니다.\n\n'
        '- 이번 비교는 이전에 선택한 학습 구조 보강을 새 기간에서 확인한 것입니다. 황사·역외 배출·실제 시설 가동 변수를 추가한 모형으로 부르지 않습니다.')
    local=regional.loc[regional.sgg_code.eq(region)]
    if len(local):
        st.dataframe(local[['model','n','mae','coverage','mean_width']].rename(columns={
            'model':'선택 지역 모형','n':'평가일','mae':'MAE','coverage':'범위 포함률','mean_width':'평균 범위 폭'}).round(3),hide_index=True,width='stretch')
    st.download_button('새 봄 기간 모형 비교 CSV',(SPRING_ROOT/'metrics.csv').read_bytes(),
        file_name='clicomap-v4-new-spring-comparison.csv',key='pw_v4_spring_csv')
