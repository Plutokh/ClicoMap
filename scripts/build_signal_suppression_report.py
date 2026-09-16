"""Render diagnosis findings and execute a small companion notebook."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import contextlib
import io
import json
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from clicomap.pipeline.common import ROOT,DATA,fingerprint,write_json,write_frame
from scripts.build_error_audit_report import table

OUT=DATA/'models/signal_suppression_v1'


def execute_notebook():
    cells=[{'cell_type':'markdown','metadata':{},'source':[
        '# 관측·CAMS 신호 약화의 원인 분석\n',
        '2023~2025년 이미 평가한 자료의 모델 내부 진단이다. 재학습·새 계절 정답 열람은 하지 않는다. '
        '입력 변경은 모델 함수의 반응 검사이며 새로운 예보나 인과 효과가 아니다. '
        '경로 기여도는 로그 평균에서의 순서 의존 분해이며 SHAP이 아니다.\n']}]
    codes=[
        "from pathlib import Path\nimport json\nimport joblib\nimport numpy as np\nimport pandas as pd\nfrom threadpoolctl import threadpool_limits\n"
        "ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap/data/models/signal_suppression_v1').exists())\n"
        "OUT=ROOT/'clicomap/data/models/signal_suppression_v1'\n"
        "cases=pd.read_parquet(OUT/'cases.parquet')\nbins=pd.read_parquet(OUT/'numeric_bins.parquet')\n"
        "print(bins.loc[(bins.year==2025)&bins.feature.isin(['pm_mean_01_20','pm_max_01_20','pm_mean_15_20','cams_pm25_forecast']),['feature','train_max','top_bin_start','largest_used_split']].to_string(index=False))\n",
        "bundle=joblib.load(ROOT/'clicomap/data/models/transport_cqr_v1/model_2025.joblib')['point']\n"
        "row=cases.loc[cases.case_id.eq('2025-03-27_47170'),bundle['columns']].copy()\n"
        "variants=pd.concat([row]*4,ignore_index=True)\nvariants['pm_mean_01_20']=[80,100,255.4,1000]\n"
        "with threadpool_limits(limits=2):\n    predictions=bundle['estimator'].predict(variants)\n"
        "np.testing.assert_array_equal(predictions,np.repeat(predictions[0],4))\n"
        "print(pd.DataFrame({'cutoff_mean':variants.pm_mean_01_20,'prediction':predictions}).to_string(index=False))\n",
        "cohorts=json.loads((OUT/'training_cohorts.json').read_text(encoding='utf-8'))\n"
        "print(json.dumps(cohorts['2025'],ensure_ascii=False,indent=2))\n"
        "test=pd.read_parquet(OUT/'input_cohorts_test.parquet')\n"
        "print(test.loc[test.year.eq(2025),['group','n','dates','model_rmse','cams_rmse','prior_rmse']].to_string(index=False))\n",
        "contribution=pd.read_parquet(OUT/'path_contributions.parquet')\n"
        "totals=contribution.groupby('case_id').log_contribution.sum()\n"
        "c=cases.set_index('case_id')\n"
        "np.testing.assert_allclose(np.exp(c.path_expected_log_base+totals.reindex(c.index)),c.prediction,atol=1e-10,rtol=0)\n"
        "print(contribution.groupby(['case_id','group']).log_contribution.sum().unstack().to_string())\n",
        "sweeps=pd.read_parquet(OUT/'response_sweeps.parquet')\n"
        "equal=sweeps.loc[sweeps.variant.eq('saturated_pm_to_top_bin_edge')]\n"
        "np.testing.assert_allclose(equal.prediction,equal.original_prediction,atol=1e-10,rtol=0)\n"
        "print('All saturated-input replacements preserved predictions:',len(equal))\n"
        "print(sweeps.loc[sweeps.case_id.eq('2025-12-07_11380')&sweeps.variant.str.startswith('cams_only=')].to_string(index=False))\n"
    ]
    namespace={}
    for i,code in enumerate(codes,1):
        output=io.StringIO()
        with contextlib.redirect_stdout(output):exec(compile(code,f'<signal-notebook-{i}>','exec'),namespace)
        cells.append({'cell_type':'code','metadata':{},'source':code.splitlines(keepends=True),'execution_count':i,
            'outputs':[{'output_type':'stream','name':'stdout','text':output.getvalue().splitlines(keepends=True)}]})
    path=ROOT/'docs/notebooks/SIGNAL_SUPPRESSION_2026-09-13.ipynb'
    path.write_text(json.dumps({'cells':cells,'metadata':{'kernelspec':{'name':'python3','display_name':'Python 3','language':'python'},'language_info':{'name':'python','version':sys.version.split()[0]}},'nbformat':4,'nbformat_minor':4},ensure_ascii=False,indent=2),encoding='utf-8')
    return path


def build():
    done=json.loads((OUT/'complete.json').read_text(encoding='utf-8'))
    for stamp in done['sources']:
        assert fingerprint(ROOT/stamp['source_file'])['sha256']==stamp['sha256']
    cases=pd.read_parquet(OUT/'cases.parquet')
    bins=pd.read_parquet(OUT/'numeric_bins.parquet')
    cohorts=json.loads((OUT/'training_cohorts.json').read_text(encoding='utf-8'))
    sweeps=pd.read_parquet(OUT/'response_sweeps.parquet')
    paths=pd.read_parquet(OUT/'path_contributions.parquet')
    # The original broad contrast condition selects improved CAMS corrections
    # in either direction. Normalize the display label without changing results.
    write_json(OUT/'contrast_label_note.json',{'stored_label':'successful_attenuation_contrast',
        'correct_interpretation':'successful CAMS correction contrast, either upward or downward',
        'selection_rule':'abs(model-y)<=5 and abs(CAMS-y)-abs(model-y)>=20; nearest prior/CAMS input pair',
        'outcomes_used_to_select_contrast':True,'note':'This is retrospective selection, not an independent success-rate estimate'})
    limits=[]
    for year in [2023,2024,2025]:
        bundle=joblib.load(DATA/f'models/transport_cqr_v1/model_{year}.joblib')['point']
        model=bundle['estimator'];cols=np.asarray(bundle['columns'])
        order=list(np.r_[cols[model.is_categorical_],cols[~model.is_categorical_]])
        for feature in ['pm_mean_01_20','pm_max_01_20','pm_mean_15_20','cams_pm25_forecast']:
            i=order.index(feature)
            values=np.concatenate([t[0].nodes['num_threshold'][(t[0].nodes['is_leaf']==0)&(t[0].nodes['feature_idx']==i)] for t in model._predictors])
            limits.append({'year':year,'feature':feature,'max_finite_used_split':float(np.max(values[np.isfinite(values)])),
                'missing_only_splits':int(np.isinf(values).sum())})
    write_frame(OUT/'finite_split_limits.parquet',pd.DataFrame(limits))
    selected=bins.loc[bins.year.eq(2025)&bins.feature.isin(['pm_mean_01_20','pm_max_01_20','pm_mean_15_20','cams_pm25_forecast']),['feature','train_max','top_bin_start']].merge(pd.DataFrame(limits).query('year==2025')[['feature','max_finite_used_split']],on='feature')
    selected.columns=['입력','학습자료 최대','최상위 구간 시작','실제 사용한 최대 유한 분기값']
    groups=paths.groupby(['case_id','group']).log_contribution.sum().unstack()
    # Persist only the numerical sources used by the report.
    short=cases.loc[cases.case_id.isin(['2025-03-27_47170','2025-12-07_11380','2025-06-23_11320']),['case_id','pm_mean_01_20','cams_pm25_forecast','prediction','pm25']]
    short.columns=['사례','전날 관측','CAMS','모델','실제']
    train_table=pd.DataFrame([{'학습 입력 조건':label,'지역·일':cohorts['2025'][key]['n'],'서로 다른 날짜':cohorts['2025'][key]['dates'],
        '다음 날 평균':cohorts['2025'][key]['actual_mean'],'다음 날 중앙값':cohorts['2025'][key]['actual_median'],
        '다음 날 75 이상':cohorts['2025'][key]['actual_ge75_n']} for label,key in [
        ('전날 ≥100, CAMS <50','prior100_cams_lt50'),('전날 ≤20, CAMS 40~80','prior_le20_cams40_80')]])
    test=pd.read_parquet(OUT/'input_cohorts_test.parquet')
    test_table=test.loc[test.year.eq(2025),['group','n','dates','model_rmse','cams_rmse','prior_rmse']].copy()
    test_table.columns=['입력 조건','지역·일','날짜 수','모델 RMSE','CAMS RMSE','전날 관측 유지 RMSE']
    response=sweeps.loc[sweeps.case_id.eq('2025-12-07_11380')&sweeps.variant.isin(['cams_only=20','cams_only=40','cams_only=60','cams_only=100','cams_only=250']),['variant','prediction']].copy()
    response.columns=['CAMS만 바꾼 값','예측']
    evidence={'saturation_edge_2025':84.55,'largest_used_cutoff_split_2025':60.35,
        'train_n':cohorts['2025']['all']['n'],'train_ge150_n':cohorts['2025']['actual_ge150']['n'],
        'train_ge150_dates':cohorts['2025']['actual_ge150']['dates'],
        'high_prior_low_cams':cohorts['2025']['prior100_cams_lt50'],
        'low_prior_high_cams':cohorts['2025']['prior_le20_cams40_80']}
    write_json(OUT/'report_evidence.json',evidence)
    report=f'''# 높은 관측·CAMS 신호가 약해지는 원인 — 2026-09-13

## 결론

직접 확인한 구조적 문제는 **관측 입력의 상위 구간 포화**다. **학습자료에 반복된 CAMS 과대예보/농도 하락 패턴**과 **극단 고농도 지속 사례 부족**은 신호 약화를 설명하는 학습 근거다. 2025년 모델을 고정한 채 내부 분기와 입력 반응을 추적했다. 특정 손실함수나 정규화의 개별 기여 크기는 재학습 비교를 하지 않아 확정하지 않았다.

2023~2025년 274,000행의 점예측을 저장 모델에서 정확히 재현했다. 네 구간 보정 방법의 점예측은 모두 같았다. 따라서 이번 점예측 약화는 구간 보정이나 확률 보정 단계에서 발생한 것이 아니다. 기존 모델·정답·새 계절 검증 고정본은 유지했다.

## 1. 강한 관측 신호를 더 이상 구별하지 못하는 구간

모델은 scikit-learn 1.9.0의 `HistGradientBoostingRegressor`다. 수치 입력을 최대 255개 구간으로 나누고 그 경계에서 분기한다. Poisson 손실은 로그 링크를 사용한다. 이 구조는 [공식 문서](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html) 및 설치된 구현에서 확인했다. 온라인 문서는 1.9.1이며, 아래 수치는 실제 저장된 1.9.0 모델에서 읽었다.

2025년 모델의 실제 경계:

{table(selected)}

`pm_mean_01_20`은 84.55를 넘으면 같은 최상위 구간이다. 더욱이 실제 학습된 나무는 이 변수에 대해 최대 **60.35**에서만 분기했다. 다른 입력을 고정하면 이 값보다 큰 유한값 사이를 구별하지 못한다. `pm_mean_15_20`에 나타나는 무한 분기는 결측 여부를 나누는 분기여서 위 표에서는 최대 유한 분기만 표시했다.

2025-03-27 안동의 다른 입력을 그대로 두고 전날 평균만 **80, 100, 255.4, 1000**으로 바꿨을 때 예측은 모두 **54.024626**으로 같았다. 전날 평균뿐 아니라 최상위 구간에 들어간 PM 관련 입력들을 각 구간의 시작 바로 위 값으로 동시에 낮춰도 원래 예측과 같았다.

이는 모델 함수가 해당 강도 차이를 잃었다는 직접적인 증거다. 다만 한 입력만 바꾸는 검사는 대기 상태의 물리적 일관성을 보장하지 않는다. 입력을 조작한 결과를 실제 예보 성능이나 인과 효과로 해석하지 않는다. 다른 변수의 변화에는 여전히 반응하므로 모델 전체가 농도 60에서 고정된다는 뜻도 아니다.

## 2. 학습자료에서 높은 신호가 자주 빗나갔던 이유

2025년 모델의 학습기간은 2018~2023년이고 유효 학습 행은 **504,875개**다. 입력 조건별 다음 날 관측은 다음과 같다. 지역·일은 서로 독립인 표본이 아니므로 실제 날짜 수도 함께 표시했다.

{table(train_table)}

전날 관측이 100 이상인데 CAMS가 50 미만인 246개 행은 16개 날짜에 집중되어 있었다. 다음 날 실제 평균은 28.61, 75 이상인 경우는 4개뿐이었다. 이 자료에서는 낮은 CAMS와 높은 직전 관측이 충돌하면 농도가 떨어지는 경우가 대부분이었다. 극단 농도가 이어진 안동 사례에 이 패턴이 적용되면 크게 낮은 예측이 나온다. 이 넓은 입력 집단은 실제 나무의 잎과 같지 않으므로 28.61을 모델의 내부 상수라고 해석하지 않는다.

반대로 전날 관측이 20 이하이고 CAMS가 40~80인 집단은 30,203개 행·881개 날짜이며 다음 날 실제 평균이 20.80이었다. CAMS 평균은 52.80이었다. 이 조건에서 CAMS를 크게 낮추는 것은 학습자료의 일반적인 패턴에 맞는다.

## 3. 정상적인 보정과 실패를 구분해야 하는 사례

{table(short)}

2025-12-07 은평구는 CAMS 52.87에 비해 전날 관측이 12.85로 낮았다. 모델은 21.47을 예측했으나 실제는 59.17이었다. 같은 해 6월 23일 도봉구는 두 신호가 각각 52.98과 13.10으로 비슷했지만 실제는 15.88, 모델은 16.99였다. 계절·지역·다른 입력은 다르므로 통제된 인과 비교는 아니며, 뒤의 사례는 정답을 보고 고른 성공적 보정 사례다.

은평구에서 다른 입력을 고정하고 CAMS만 높인 반응:

{table(response)}

CAMS를 높이면 대체로 예측이 올라가지만 상승 폭이 작고 일부 구간에서는 단조롭지 않다. 해당 모델에는 단조성 제약이 없다. 단조성만 강제해도 구간 포화나 없는 배출 정보를 해결할 수 있다고 보지는 않는다.

안동에서는 3월 26일 15~20시 평균이 **666.0**, 같은 날 01~06시 평균이 **15.67**, 하루 최대가 **985.0**이었다. 다음 날 입력에는 강한 상승 신호가 실제로 존재했지만 여러 PM 입력이 이미 최상위 구간에 들어갔다. 모델은 3월 27일 실제 248.0에 대해 54.02를 예측했다.

## 4. 드문 고농도와 평상시 오차의 불균형

학습자료에서 실제 농도 150 이상은 **25개 지역·일, 7개 날짜**뿐이다. 504,875행 중 약 **0.00495%**다. 학습 최대 실제 농도는 207.875로, 2025년 안동·예천의 248~320은 이를 넘었다.

모델 설정은 나무 220개, 나무당 최대 잎 31개, 최소 잎 표본 80개, L2 정규화 5, 학습률 0.07, 조기 종료 없음이다. 극단 사례 25개만으로는 최소 표본 80개짜리 순수한 고농도 잎을 만들 수 없다. 다만 여러 나무의 반복 보정과 Poisson 로그 링크가 있으므로 '출력이 학습 정답 최대값을 절대 넘을 수 없다'고 단정하지 않는다. 이 모델에서 확인한 것은 실제 분기 포화와 극단 사례 부족이다.

정규화·나무 크기·손실함수의 개별 영향은 통제된 재학습 비교가 필요하다. 이번 분석에서 그것들의 효과를 수치로 추정하거나 최적 설정을 선택하지 않았다.

## 5. CAMS 또는 전날 관측을 그대로 따르면 해결되는가

입력만으로 정의한 집단 전체에서 비교했다. 모두 기존 2025년 재사용 진단이며 새 모델 선택용 독립 검증은 아니다.

{table(test_table)}

`prior_le20_cams40_80` 집단 전체에서는 모델 RMSE **7.19**, CAMS 원값 **26.07**이다. 안동과 비슷한 `prior100_cams_lt50` 집단에서는 모델 **69.64**, CAMS **83.12**, 전날 관측 유지 **107.44**였다. 해당 집단은 20개 행·6개 날짜로 작고 오차도 크다. 한 실패 사례를 근거로 CAMS 가중치를 일괄 높이거나 전날 농도를 예측 하한으로 삼는 것은 지지되지 않는다.

## 6. 모델 경로 분해의 추가 확인

나무의 학습 표본 수로 각 노드의 최종 잎값 기대치를 계산한 뒤, 경로를 따라 자식−부모 차이를 합산했다. **로그 평균**에서 기대 기준값과 기여도를 더하고 지수 변환하면 원래 점예측을 정확히 복원한다. 이 방법은 분기 순서에 의존하며 SHAP이나 인과 기여도가 아니다.

- 은평 12월 7일: CAMS 로그 기여 **{groups.loc['2025-12-07_11380','cams']:.3f}**, 최근 PM **{groups.loc['2025-12-07_11380','recent_pm']:.3f}**, 지역 정보 **{groups.loc['2025-12-07_11380','geography']:.3f}**. CAMS는 예측을 올리는 방향으로 작동했다. 낮은 최근 관측과 다른 조건이 함께 작용해 최종값이 낮아졌다.
- 안동 3월 27일: 최근 PM 로그 기여 **{groups.loc['2025-03-27_47170','recent_pm']:.3f}**. 높은 관측을 완전히 무시한 것은 아니지만, 구간 포화 이후 더 높은 강도를 반영할 방법이 제한되어 있다.

개별 특징·묶음별 전체 값은 `path_contributions.parquet`에 있다. 선택 사례 13개와 추가 실제 입력 240개에서 직접 나무를 순회한 값이 라이브러리 예측과 일치했다. 결측/범주형 분기와 상위 분기값 이상의 동일 예측을 별도 테스트 2개로 확인했다.

## 다음 실험에 반영할 판단

1. **높은 농도의 연속적인 크기를 보존하는 구조를 우선 비교:** 현재 관측·CAMS를 연속값으로 사용하는 기준 예측에 모델이 보정량을 더하는 방식 등, 최상위 나무 구간에 모든 강도 정보가 묶이지 않는 후보가 필요하다. 아직 검증된 개선 모델은 아니다.
2. **충돌 신호를 구분할 입력 보강:** 주변 지역의 동시 상승, 발행 전에 확보 가능한 수송 기상·산불 배출 정보를 사용해 'CAMS 과대예보'와 '실제 유입/고농도 지속'을 구분해야 한다.
3. **극단 사건 단위 학습·평가:** 25개 행을 독립 사례 25개로 세지 않고 사건·날짜별로 검증한다. 가중치 변경은 급하강·거짓 상승의 과대예측과 함께 평가한다.
4. **단순 설정 변경의 한계:** `max_bins`는 이미 허용 최대 255다. 일반적인 단조 로그 변환은 순위 기반 구간 분할의 정보 손실을 근본적으로 복구하지 못한다. 규제 완화나 단조 제약의 효과는 별도 실험이 필요하다.

봄 독립 검증용 고정 모델은 보존한다. 이번 이미 본 사건들은 새 후보를 설계하는 개발 근거이며 성능 개선의 독립 증거가 아니다.

## 산출물과 재현

- `scripts/diagnose_signal_suppression.py`: 모델·입력 검증, 세 연도 전체 점예측 재현, 구간 경계, 학습 집단, 입력 반응, 경로 분해.
- `clicomap/data/models/signal_suppression_v1/`: `numeric_bins`, `finite_split_limits`, `training_cohorts`, `input_cohorts_test`, `response_sweeps`, `path_contributions`, `model_profiles`, `complete`.
- `docs/notebooks/SIGNAL_SUPPRESSION_2026-09-13.ipynb`: 실제 실행 결과와 재검산 코드.
- 사례 파일의 기존 `successful_attenuation_contrast` 라벨은 선정 수식상 상향/하향을 모두 포함한 **성공적 CAMS 보정 사례**다. 해석 정정은 `contrast_label_note.json`에 남겼으며 선택 행과 수치는 바꾸지 않았다.
'''
    path=ROOT/'docs/SIGNAL_SUPPRESSION_2026-09-13.md'
    path.write_text(report,encoding='utf-8')
    nb=execute_notebook()
    write_json(OUT/'report_checks.json',{'report':fingerprint(path),'notebook':fingerprint(nb),
        'builder':fingerprint(Path(__file__).resolve()),'executed_notebook_cells':5,'unit_tests_passed':2,
        'completed_at':pd.Timestamp.now(tz='UTC').isoformat()})
    print('Report and five executed notebook checks complete',flush=True)


if __name__=='__main__':build()
