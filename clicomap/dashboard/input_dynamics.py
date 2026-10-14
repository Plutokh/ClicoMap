"""Reviewed regional input associations, separate from policy calculations."""
from .evidence_notes import caption as evidence_caption
import hashlib
import json
from pathlib import Path
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.data_access.paths import DataPaths, REPOSITORY
from clicomap.research_validation.input_dynamics import LABELS, UNITS
from clicomap.utils.file_revision import file_revision
from . import theme

ROOT = REPOSITORY/'data/input_dynamics/2026-10-14'


@st.cache_data(max_entries=4, show_spinner=False)
def _verified(revisions, output_revisions):
    report = json.loads(Path(revisions[0][0]).read_text(encoding='utf-8'))
    if not report.get('sources_and_code_unchanged'):
        raise ValueError('분석 중 자료 또는 코드가 바뀐 기록입니다.')
    expected={str(key).replace('\\','/'):value for key,value in report['source_code_sha256'].items()}
    for revision in revisions[1:]:
        path = Path(revision[0])
        relative = path.relative_to(REPOSITORY).as_posix()
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected.get(relative):
            raise ValueError('현재 입력·분석 코드와 저장된 결과의 버전이 다릅니다. 재분석이 필요합니다.')
    for revision in output_revisions:
        path=Path(revision[0]); record=report['outputs'][path.name]
        if hashlib.sha256(path.read_bytes()).hexdigest() != record['sha256']:
            raise ValueError('분석 산출물의 출처 검사가 맞지 않습니다.')
    return report


@st.cache_data(max_entries=12, show_spinner=False)
def _table(revision, region):
    return pd.read_parquet(revision[0], filters=[('region', '==', region)])


@st.cache_data(max_entries=4, show_spinner=False)
def _previous(revisions, current_hash):
    meta=json.loads(Path(revisions[0][0]).read_text(encoding='utf-8'))
    for revision,field in zip(revisions[1:],['table_sha256','prior_receipt_sha256','comparison_code_sha256']):
        if hashlib.sha256(Path(revision[0]).read_bytes()).hexdigest()!=meta[field]:
            raise ValueError('이전 모형 대조 자료·코드의 버전이 다릅니다.')
    if current_hash!=meta['current_sha256']:
        raise ValueError('이전 모형 대조가 현재 일별 결과와 다릅니다.')
    return meta,pd.read_csv(revisions[1][0],dtype={'region':str})


def render(region):
    if not (ROOT/'evaluation.json').exists():
        st.info('이 지역의 변수·시차 분석 자료가 아직 준비되지 않았습니다.')
        return
    try:
        paths = DataPaths.from_environment()
        # The audit is tied to the repository's original data paths. An alternate
        # data root must never silently reuse its results.
        names = ('clicomap/research_validation/input_dynamics.py',
                 'clicomap/research_validation/policy_reliability.py',
                 'clicomap/research_validation/normal_context.py',
                 'clicomap/data_access/policy_history.py', 'scripts/research/audit_input_dynamics.py')
        report = _verified(tuple(file_revision(p) for p in [ROOT/'evaluation.json',
            paths.processed/'pm25_sgg_daily.parquet', paths.processed/'weather_sgg_daily.parquet',
            *(REPOSITORY/n for n in names)]), tuple(file_revision(p) for p in sorted(ROOT.glob('*.parquet'))))
        tables = {name: _table(file_revision(ROOT/(name + '.parquet')), region)
                  for name in ('associations', 'conditional_pm', 'hindcast_metrics', 'joint_response')}
    except (OSError, KeyError, ValueError) as exc:
        st.info(f'변수 관계 자료를 확인할 수 없습니다: {exc}')
        return
    a = tables['associations']
    if a.empty:
        st.info('이 지역은 분석에 필요한 유효일이 부족합니다.')
        return
    st.markdown('#### 어떤 입력이 함께 움직이고, 며칠 뒤의 값과 관련될까요?')
    evidence_caption('2018–2025년 지역별 장기 통계입니다. 선택한 시행일의 원인 분석과는 별개이며 정책 변화의 인과 분석은 아닙니다. 최소 90쌍, 결측일의 달력 간격을 유지합니다.')
    methods = {'raw_pearson': '원자료 · 선형상관', 'raw_spearman': '원자료 · 순위상관',
               'calendar_adjusted': '계절·추세·요일 보정', 'daily_difference': '전일 대비 변화'}
    method = st.selectbox('상관행렬의 비교 기준', list(methods), index=2,
                          format_func=methods.get, key='pw_dynamics_method')
    matrix = a.loc[a.method.eq(method) & a.lag_days.eq(0)].pivot(index='predictor', columns='target', values='correlation')
    counts = a.loc[a.method.eq(method) & a.lag_days.eq(0)].pivot(index='predictor', columns='target', values='n')
    fig = go.Figure(go.Heatmap(z=matrix.to_numpy(), x=[LABELS[f] for f in matrix.columns],
        y=[LABELS[f] for f in matrix.index], zmin=-1, zmax=1, colorscale='RdBu', reversescale=True,
        customdata=counts.reindex(index=matrix.index, columns=matrix.columns).to_numpy(),
        hovertemplate='%{y} ↔ %{x}<br>상관 %{z:.3f}<br>유효 %{customdata}쌍<extra></extra>'))
    fig.update_layout(height=400, margin=dict(l=20,r=20,t=10,b=30))
    st.plotly_chart(theme.style_fig(fig), width='stretch')
    st.markdown('##### 두 변수의 시간차 관계')
    evidence_caption('아래 그래프는 계절·추세·요일 보정과 전일 대비 변화를 함께 비교합니다. 위의 선택은 상관행렬에만 적용됩니다.')
    fields = list(dict.fromkeys(a.predictor))
    left, right = st.columns(2)
    predictor = left.selectbox('앞선 날짜의 입력 X', fields, index=fields.index('wind_speed_mean_ms') if 'wind_speed_mean_ms' in fields else 0,
        format_func=lambda f: LABELS[f], key='pw_dynamics_x')
    target = right.selectbox('뒤 날짜의 값 Y', fields, index=fields.index('pm25'),
        format_func=lambda f: LABELS[f], key='pw_dynamics_y')
    lag = a.loc[a.predictor.eq(predictor) & a.target.eq(target) & a.method.isin(['calendar_adjusted','daily_difference'])]
    fig = go.Figure()
    for name in ('calendar_adjusted', 'daily_difference'):
        rows = lag.loc[lag.method.eq(name)].sort_values('lag_days')
        fig.add_trace(go.Scatter(x=rows.lag_days, y=rows.correlation, mode='lines+markers', name=methods[name],
            customdata=rows.n, connectgaps=False, hovertemplate='%{x}일 뒤 · 상관 %{y:.3f}<br>유효 %{customdata}쌍<extra>%{fullData.name}</extra>'))
    fig.update_layout(height=290, margin=dict(t=15,b=25), xaxis_title='X가 Y보다 앞선 일수 · 0은 같은 날',
        yaxis_title='상관계수', yaxis_range=[-1,1], xaxis_dtick=1, legend=dict(orientation='h',y=1.2))
    st.plotly_chart(theme.style_fig(fig), width='stretch')
    evidence_caption('양의 시차 k는 X(t−k)와 Y(t)의 관계입니다. 가장 큰 상관의 날짜를 확정적인 영향 지연으로 해석하지 않습니다. 보정은 2023년까지의 자료로 맞춘 연주기 2개·선형 추세·요일이며, 정상성이나 교란 제거를 보장하지 않습니다.')
    st.markdown(f'#### {LABELS[predictor]}과 PM2.5의 다변량 연관')
    evidence_caption('이 표의 결과 대상은 PM2.5로 고정되어 있습니다. 위의 Y 선택은 두 변수의 시간차 그래프에만 적용됩니다.')
    coeff = tables['conditional_pm']
    coeff = coeff.loc[coeff.predictor.eq(predictor) & coeff.hac_days.eq(14)]
    if not coeff.empty:
        display = coeff[['lag_block','coefficient','low_95','high_95','n']].copy()
        display['lag_block'] = display.lag_block.astype(str).map({'1':'1일 전', '2':'2일 전', '3_4':'3–4일 전 평균', '5_7':'5–7일 전 평균'})
        st.dataframe(display.rename(columns={
            'lag_block':'이전 날짜 묶음', 'coefficient':f'입력 평균 +1 {UNITS[predictor]}당 PM2.5 연관 (µg/m³)',
            'low_95':'95% 범위 하한', 'high_95':'95% 범위 상한', 'n':'동시 유효일'}), hide_index=True, width='stretch',
            column_config={f'입력 평균 +1 {UNITS[predictor]}당 PM2.5 연관 (µg/m³)':st.column_config.NumberColumn(format='%.2f'),
                           '95% 범위 하한':st.column_config.NumberColumn(format='%.2f'),
                           '95% 범위 상한':st.column_config.NumberColumn(format='%.2f')})
    evidence_caption('다른 기상·과거 농도·계절·추세·요일을 함께 통제한 선형 계수입니다. 3_4는 3–4일 전 두 날의 평균입니다. 2018–2023 학습, 실제 달력의 14일 HAC 보정, 개별 계수의 근사 95% 범위이며 여러 비교를 동시에 보장하지 않습니다. 물리적 기여율이나 정책효과 신뢰구간이 아닙니다.')
    with st.expander('입력 하나의 변화와 다른 값의 예측상 연관'):
        response = tables['joint_response']
        response = response.loc[response.predictor.eq(predictor) & response.test_year.eq(2025)]
        st.dataframe(response[['target','target_unit','sum_lag_coefficients','model']].assign(target=lambda f:f.target.map(LABELS)).rename(
            columns={'target':'다음 날의 값', 'target_unit':'결과 단위', 'sum_lag_coefficients':f'포함된 모든 과거일 X +1 {UNITS[predictor]}당 변화', 'model':'사전 선택 모형'}), hide_index=True, width='stretch')
        evidence_caption('다른 과거 입력을 고정하고 이 입력만 포함된 모든 과거일에 1단위 높일 때의 선형 적합값 변화입니다. 농도·풍속·혼합고·강수의 0 하한을 적용하기 전 계수입니다. 서로 연관된 기상을 따로 바꾸는 조합은 실제로 불가능할 수 있습니다. 인과적 충격반응이나 미래 기상 예보가 아닙니다. own_history 모형의 다른 입력 계수 0은 해당 모형이 입력을 사용하지 않는다는 뜻입니다.')
    with st.expander('시차를 추가했을 때 이후 연도에서의 성능·출처'):
        scores = tables['hindcast_metrics']
        scores = scores.loc[scores.target.eq('pm25')]
        display = scores[['test_year','model','mae','rmse','coverage','n']].copy()
        display['coverage'] = display.coverage * 100
        st.dataframe(display.rename(columns={
            'test_year':'평가연도','model':'모형','mae':'MAE (µg/m³)','rmse':'RMSE (µg/m³)','coverage':'90% 구간 실제 포함률','n':'동일 평가일'}), hide_index=True, width='stretch',
            column_config={'90% 구간 실제 포함률':st.column_config.NumberColumn(format='%.1f%%'),
                           'MAE (µg/m³)':st.column_config.NumberColumn(format='%.2f'),
                           'RMSE (µg/m³)':st.column_config.NumberColumn(format='%.2f')})
        evidence_caption('own_history=농도 자체의 이전 1–7일; joint_1/3/7=모든 입력의 이전 1/3/7일; distributed=1·2·3–4·5–7일 묶음. selected_pretest는 평가연도 전에 선택한 모형입니다. Y−3까지 학습 → Y−2 선택·재적합 → Y−1 구간 보정 → Y 평가. 계수·시차를 평가결과에 맞춰 바꾸지 않았습니다.')
        evidence_caption('최종 확정 관측·재분석을 사용한 과거 재현입니다. 당시 발표 시각은 미검증이며 2024/2025는 이전 연구에서도 살펴본 연도입니다. 새 운영 예보 또는 검증된 정책 반응모형으로 적용하지 않습니다. 90% 구간의 실제 포함률을 함께 확인하세요.')
        try:
            prior,matched=_previous(tuple(file_revision(p) for p in [ROOT/'previous_model_matched.json',
                ROOT/'previous_model_matched.csv',REPOSITORY/'data/policy_reliability/2026-10-13/evaluation.json',
                REPOSITORY/'scripts/research/compare_input_dynamics_previous.py']),report['outputs']['pm_predictions.parquet']['sha256'])
            pm=prior['region_equal_weight_mae']
            st.info(f'이전 연구 모형과 같은 {prior["paired_region_days"]:,}개 지역·일을 대조한 2025년 전국 MAE: '
                    f'이전 {pm["previous_mae"]:.3f}, 이번 다변량 {pm["multivariate_mae"]:.3f} µg/m³. '
                    '전체 성능 개선을 확인하지 못해 기본 모형은 교체하지 않았습니다.')
            st.dataframe(matched.loc[matched.region.eq(region)].rename(columns={'region':'지역','n':'동일 평가일',
                'previous_mae':'이전 연구 MAE','multivariate_mae':'이번 다변량 MAE'}),hide_index=True,width='stretch')
            evidence_caption('이전 모형은 2024년 상반기, 이번 모형은 2023년에 선택했습니다. 학습·보정 절차도 달라 같은 날짜 성능 대조는 시차 추가만의 통제 실험이 아닙니다. 평가 결과로 지역별 승자를 다시 고르지 않았습니다.')
        except (OSError,KeyError,ValueError) as exc:
            evidence_caption(f'이전 연구 모형 대조는 확인하지 못했습니다: {exc}')
        evidence_caption('아래 CSV에는 선택한 지역의 전체 분석 결과를 담습니다. 화면의 X/Y·상관행렬 기준으로 한정한 내려받기가 아닙니다.')
        for index, url in enumerate(report['references'], 1):
            from urllib.parse import urlparse
            st.markdown(f'[분석 방법·연구 원문 {index} · {urlparse(url).netloc}]({url})')
        for name, frame in tables.items():
            label={'associations':'상관·시차 결과','conditional_pm':'다변량 조건부 계수',
                   'hindcast_metrics':'이후 연도 재현 성능','joint_response':'입력 간 예측상 연관'}[name]
            st.download_button(f'이 지역 {label} CSV', frame.to_csv(index=False).encode('utf-8-sig'),
                file_name=f'clicomap-{region}-{name}.csv', mime='text/csv', key='pw_dynamics_download_'+name)
