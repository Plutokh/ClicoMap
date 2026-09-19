"""Build the model-change record, executed notebook, and source receipt."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import contextlib
import io
import json
import numpy as np
import pandas as pd
from clicomap.pipeline import continuous_anchor as ca,continuous_anchor_blend as cb
from clicomap.pipeline.common import ROOT,fingerprint,write_json
from clicomap.pipeline.provenance import verify_fingerprint
from scripts.build_error_audit_report import table as markdown_table


def table(frame):
    # Keep small coverage changes and intervals near zero visible in the report.
    display=frame.copy()
    for column in display.select_dtypes(include='floating'):
        display[column]=display[column].map(lambda value:f'{value:.5f}')
    return markdown_table(display)


def notebook(name):
    codes=[
        "from pathlib import Path\nimport json\nimport numpy as np\nimport pandas as pd\n"
        "ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap/data/models/continuous_anchor_blend_v1').exists())\n"
        "OUT=ROOT/'clicomap/data/models/continuous_anchor_blend_v1'\n"
        "selection=json.loads((OUT/'selection_before_2025.json').read_text(encoding='utf-8'))\n"
        "name=selection['selected']\nprint('Selected from development only:',name)\nprint('Eligible:',selection['eligible'])\n",
        "summary=pd.read_parquet(OUT/'verification/metric_summary.parquet')\n"
        "selected=summary.loc[summary.experiment.eq('continuous_anchor_blend_v1')&summary.model.isin(['static',name])]\n"
        "print(selected.to_string(index=False))\n",
        "cases=pd.read_parquet(OUT/'verification/cases.parquet')\n"
        "print(cases[['case_id','pm25','old_prediction','prediction','continuous_anchor']].to_string(index=False))\n"
        "print(pd.read_parquet(OUT/'verification/response.parquet')[['cutoff_mean_variant','prediction']].to_string(index=False))\n",
        "for year in [2023,2024,2025]:\n"
        "    x=pd.read_parquet(OUT/f'{name}_{year}.parquet').dropna(subset=['pm25'])\n"
        "    err=x.prediction-x.pm25\n"
        "    r=json.loads((OUT/f'results_{year}.json').read_text(encoding='utf-8'))[name]\n"
        "    np.testing.assert_allclose(np.sqrt(np.mean(err**2)),r['point']['rmse'])\n"
        "    print(year,'paired weekly RMSE difference interval:',r['rmse_difference_week95'])\n",
        "checks=json.loads((OUT/'verification/checks.json').read_text(encoding='utf-8'))\n"
        "assert checks['development_selection_reproduced'] and not checks['new_season_targets_read']\n"
        "print('Exact saved forecast replays:',checks['full_saved_replay_rows'])\n"
        "print('Independent calibration recomputations:',checks['calibration'])\n"
        "print('2025 was reused; 2026 independent-season validation remains pending.')\n"
    ]
    cells=[{'cell_type':'markdown','metadata':{},'source':['# 연속 농도 보정 모델 수정\n','실측 자료 재검산. 2023~2024 개발 및 이미 본 2025 재사용 진단이며 독립 검증이 아니다.\n']}]
    namespace={}
    for i,code in enumerate(codes,1):
        stream=io.StringIO()
        with contextlib.redirect_stdout(stream):exec(compile(code,f'<continuous-anchor-notebook-{i}>','exec'),namespace)
        cells.append({'cell_type':'code','metadata':{},'source':code.splitlines(keepends=True),'execution_count':i,
                      'outputs':[{'output_type':'stream','name':'stdout','text':stream.getvalue().splitlines(keepends=True)}]})
    path=ROOT/'docs/notebooks/CONTINUOUS_ANCHOR_2026-09-13.ipynb'
    path.write_text(json.dumps({'cells':cells,'metadata':{'kernelspec':{'name':'python3','display_name':'Python 3','language':'python'},
        'language_info':{'name':'python','version':sys.version.split()[0]}},'nbformat':4,'nbformat_minor':4},ensure_ascii=False,indent=2),encoding='utf-8')
    return path


def build():
    out=cb.OUT;selected=json.loads((out/'selection_before_2025.json').read_text(encoding='utf-8'));name=selected['selected']
    assert name!='static','No accepted revised model; write a rejection report instead'
    checks=json.loads((out/'verification/checks.json').read_text(encoding='utf-8'))
    for stamp in checks['sources']:
        verify_fingerprint(stamp)
    summary=pd.read_parquet(out/'verification/metric_summary.parquet')
    chosen=summary.loc[summary.experiment.eq(out.name)&summary.model.isin(['static',name])].copy()
    cases=pd.read_parquet(out/'verification/cases.parquet')
    response=pd.read_parquet(out/'verification/response.parquet')
    family,weight=cb.CANDIDATES[name]
    ci=[]
    for year in [2023,2024,2025]:
        r=json.loads((out/f'results_{year}.json').read_text(encoding='utf-8'))[name]
        ci.append({'year':year,**r['rmse_difference_week95']})
    rejected=[]
    for directory in [ca.OUT,cb.OUT]:
        s=json.loads((directory/'selection_before_2025.json').read_text(encoding='utf-8'))
        rejected.extend({'실험':directory.name,'후보':n,'미통과 조건':', '.join(c) or '없음'} for n,c in s['rejected_conditions'].items())
    test=json.loads((out/'verification/test_result.json').read_text(encoding='utf-8'))
    text=f'''# 고농도 연속값을 보존하는 모델 수정 · 2026-09-13

**수정·실제 학습·개발 기준 선택 완료. 선택 후보는 `{name}`입니다.** 기존 점예측에 {family} 연속값 후보를 {weight:.0%} 혼합합니다. 보정 비중은 2023~2024년으로 선택한 뒤 고정했고, 2025년은 재사용 진단입니다. 새 2026년 연구 모델도 학습·저장했습니다. 관측 도착 이력이 검증된 운영 모델이나 새 계절 독립 검증 통과 모델은 아닙니다.

2025 전체 RMSE는 5.616→5.520으로 약 1.7%, 고농도 RMSE는 13.615→13.126으로 약 3.6% 줄었습니다. 안동 3월 27일의 고농도 지속은 실제 248에 대해 54.0→183.5로 개선됐지만, 3월 26일 첫 급등은 실제 약 320에 여전히 약 40으로 실패합니다. 2024 개발자료의 급하강 RMSE는 7.996→8.394로 약 5.0% 증가해 보호 한계에 가깝습니다. 2025 고농도 평균 과소편향은 −5.454→−5.480으로 개선되지 않았습니다. 구조적 문제를 완화했으나 모든 실패를 해결한 것은 아닙니다.

## 무엇을 바꿨나

기존 나무 모델은 높은 관측들이 같은 최상위 구간에 들어가면 농도의 크기를 구분하지 못했습니다. 나무 밖에 `A=max(1,0.75×최근관측+0.25×CAMS)`라는 연속값 기준을 두었습니다. 최근관측은 전날 01~20시 평균과 15~20시 평균 중 사용 가능한 값의 평균이며, 둘 다 없으면 CAMS로 대체합니다. 정답·대상일 관측은 사용하지 않습니다.

가산 후보는 `max(0,A+오차보정모델)`입니다. 비율 후보는 `A×비율보정모델`이며, `y/A`를 학습하고 A를 가중치로 줘 농도 단위 Poisson 오차 목적을 유지합니다. 기존 26개 입력과 A의 로그·농도/A 비율 4개를 사용합니다. 220개 나무, 최소 잎 80개, L2 5 등 기존 설정을 유지했습니다. 비율 후보의 가중치는 학습 구간 분할에도 영향을 줄 수 있으므로 단일 원인의 효과를 분리한 실험으로 해석하지 않습니다.

완전 교체 후보는 개발자료의 전체 오차·급하강 보호 조건 등을 통과하지 못했습니다. 그래서 **기존 예측×(1−w)+연속값 후보×w**, w=25/50/75% 여섯 후보를 추가 비교했습니다. 기존 보호 조건은 완화하지 않았습니다. 선택 결과는 `selection_before_2025.json`에 먼저 고정했습니다. 구간은 기존 분위수 형태를 새 점예측만큼 이동한 뒤, 전년도 정답으로 다시 보정했습니다. 새 분위수 모델을 별도로 학습한 것은 아닙니다.

## 동일 지역·일 비교

단위는 µg/m³이며 고농도는 실제 PM2.5≥35입니다. 2023~2024는 개발, 2025는 이미 여러 차례 본 진단자료입니다. 전체 요청 274,000행을 유지하고 유효 정답이 있는 지역·일만 오차 분모에 사용했습니다. 급상승/급하강은 실제 농도−전날 01~20시 관측이 각각 ≥20/≤−20인 평가 집단입니다. 이 사후 집단으로 예측 경로를 선택하지 않습니다.

{table(chosen[['year','model','n','rmse','mae','high_rmse','high_bias','rise_rmse','fall_rmse']].round(4))}

95% **예측구간**의 포함률과 폭은 아래와 같습니다. 개별 미래값에 대한 구간이며 모델 평균의 신뢰구간과 다릅니다. 시계열·공간 의존성 때문에 명목 95%의 미래 보장을 주장하지 않습니다.

{table(chosen[['year','model','coverage95','high_coverage95','width95','score95']].round(5))}

새 모델−기존 모델 RMSE 차이의 주별 묶음 부트스트랩 95% 구간입니다. 600회 재표집하며 같은 주의 지역을 함께 뽑았습니다. 주 사이 의존성이 제한적이라는 가정이 있고, 모델 선택 불확실성까지 반영한 독립 검정은 아닙니다. 0을 포함하면 개선이 확실하다고 단정할 수 없습니다.

{table(pd.DataFrame(ci)[['year','lower','upper','blocks','draws']].round(5))}

## 기존 실패 사례에서의 변화

사례들은 앞선 원인 분석에서 이미 고른 진단 예시입니다. 대표성 있는 별도 시험 표본이 아니며 모델 선택에 2025 사례별 오차를 사용하지 않았습니다.

{table(cases[['case_id','pm25','old_prediction','prediction','continuous_anchor']].round(4))}

안동 2025-03-27의 다른 입력을 고정하고 전날 평균만 바꾼 반응 검사입니다. 현실적으로 일관된 기상·농도 시나리오나 실제 예보로 해석하지 않습니다. 연속 입력 경로가 생겨도 나무 보정 경로가 함께 바뀌므로 모든 구간에서 단조 증가하거나 고농도 정답을 맞힌다는 보장은 없습니다.

{table(response[['cutoff_mean_variant','prediction','continuous_anchor']].round(5))}

## 선택 기준과 검수

{table(pd.DataFrame(rejected))}

전체 RMSE/MAE, 고농도 RMSE·편향, 급상승/급하강 RMSE, 95% 폭·구간점수·계절별/고농도 포함률 조건을 함께 적용했습니다. 통과 후보는 `{', '.join(selected['eligible'])}`입니다. 한 번의 작은 개선을 확정적 신뢰성 향상으로 표시하지 않습니다.

- {len(checks['metrics'])}개 결과표의 주요 지표를 저장 행에서 독립 공식으로 다시 계산했습니다. 지역·일 키와 정답을 원본 입력 패널과 전수 대조했습니다.
- 선택 모델의 2023~2025년 저장 후 재생 {sum(checks['full_saved_replay_rows'].values()):,}행이 점예측·확률·90/95% 경계까지 정확히 일치했습니다.
- 2023~2026년 모델의 보정량을 정렬 순위 공식으로 별도 검산했습니다. 매년 보정 정답은 12월 30일까지이며 1월 1일 예보의 전날 21시 발행 전 도착 가정을 지킵니다.
- 전체 테스트 결과: **{test['passed']}개 통과**. 미래 정답 차단, 결측 관측 대체, 연속 농도 반응, 혼합 비중, 확률·구간·출력 순서와 기존 기능을 확인했습니다.
- 실제 정답 없는 2025년 입력 7행으로 CLI를 실행했고 저장된 기대 결과와 정확히 일치했습니다. 이는 추론 경로 검수이며 새 계절 검증이 아닙니다.
- 기존 봄 고정 모델·프로토콜의 해시를 전후 검증했습니다. 최초 실행의 출력 인덱스 비교 오류는 실패 실행을 따로 보존하고 출력 인덱스만 정규화한 뒤 처음부터 재실행했습니다.

## 저장 모델과 실행법

2026용 `{out.relative_to(ROOT).as_posix()}/model_2026.joblib`: 점모델 학습 2018~2024, 보정 2025-01-01~12-30. 기존 봄 연구 모델을 덮어쓰지 않습니다. 새 계절 관측 미확보로 독립 검증은 대기 중입니다.

입력 Parquet은 `sgg_code`, KST 기준 날짜 `date`와 26개 발행시각 입력을 포함해야 합니다. `pm25` 정답 열이 있으면 거부합니다. 원본 수신 시각·잠정 관측 수정 이력은 아직 확인되지 않아 현재 평가는 확정 관측의 과거 시각 제한 재현입니다.

```powershell
.venv-policy/Scripts/python.exe -m clicomap.pipeline.continuous_anchor_blend --model clicomap/data/models/continuous_anchor_blend_v1/model_2026.joblib --input YOUR_INPUT.parquet --output YOUR_FORECAST.parquet
```

실제 2025년 입력·결과를 이용하는 실행 가능한 예시는 `verification/inference_example_2025.parquet`와 `{name}_2025.joblib`입니다. 2026용 모델에 2025년 입력을 넣으면 학습/보정 시점 중복으로 거부합니다. 모델과 입력 연도를 혼용하지 않아야 합니다.

재현 근거: [첫 실험 코드](../clicomap/pipeline/continuous_anchor.py), [선택 모델 코드](../clicomap/pipeline/continuous_anchor_blend.py), [첫 프로토콜](../examples/continuous_anchor_protocol_v1.json), [혼합 프로토콜](../examples/continuous_anchor_blend_protocol_v1.json), [독립 검산 코드](../scripts/verify_continuous_anchor.py), [실행된 노트북](notebooks/CONTINUOUS_ANCHOR_2026-09-13.ipynb).

남은 핵심은 높은 농도 신호가 실제로 지속되는지 판단할 주변 관측·이동 방향 특징과 새 계절 검증입니다. 극단값 희소성·단일 측정소 대표성 문제는 이 구조 변경으로 해소되지 않았습니다.
'''
    path=ROOT/'docs/CONTINUOUS_ANCHOR_2026-09-13.md';path.write_text(text,encoding='utf-8')
    nb=notebook(name)
    rows=chosen[['year','model','rmse','mae','high_rmse','fall_rmse','coverage95','high_coverage95','width95']].to_dict(orient='records')
    receipt={'schemaVersion':1,'items':[{'id':'continuous-anchor-model-fix','title':'연속 농도 보정 모델의 실제 비교 결과','queries':[{
        'id':'continuous-anchor-verified-metrics','source':{'label':'ClicoMap 연도별 저장 예측과 독립 재계산',
            'files':[{'label':'continuous_anchor_blend_v1/results_YEAR.json'},{'label':'verification/metric_summary.parquet'},{'label':'verification/checks.json'}],
            'filters':['2023~2024 개발 및 재사용 2025 진단; 유효 관측 지역·일','고농도: 실제 PM2.5 ≥35 µg/m³'],
            'caveats':['2025는 독립 시험이 아님; 새 2026 계절 검증 미실행','확정 관측의 시각 제한 재현; 실제 원본 도착/수정 이력 미확인','RMSE 개선 폭이 작고 주별 부트스트랩은 선택 불확실성을 반영하지 않음']},
        'rows':rows,'columns':list(rows[0]),'preview':{'kind':'aggregate','note':'기존 정적 모델과 개발 기준으로 선택한 수정 모델'},
        'reportingPeriod':'2023-01-01 ~ 2025-12-31',
        'methods':[{'language':'calculation','code':'RMSE=sqrt(mean((prediction-pm25)^2)); MAE=mean(abs(prediction-pm25)); coverage95=mean(lower_95<=pm25<=upper_95); width95=mean(upper_95-lower_95). Selection uses 2023/2024 only with unchanged guards.'}]
    }]}]}
    receipt['items'].append({'id':'continuous-anchor-extreme-cases','title':'고농도 지속의 개선과 첫 급등의 남은 실패','queries':[{
        'id':'continuous-anchor-case-comparison','source':{'label':'ClicoMap 기존 진단 사례 재예측',
            'files':[{'label':'verification/cases.parquet'}],
            'filters':['앞선 신호 약화 진단에서 선택한 2025년 사례'],
            'caveats':['이미 본 사례의 진단이며 별도 독립 시험이 아님','사례의 실제 농도는 평가에만 사용하고 모델 입력에는 사용하지 않음']},
        'rows':cases[['case_id','pm25','old_prediction','prediction']].to_dict(orient='records'),
        'columns':['case_id','pm25','old_prediction','prediction'],
        'preview':{'kind':'sample','note':'기존 원인 분석의 2025년 사례 7개'},'reportingPeriod':'2025',
        'methods':[{'language':'calculation','code':'Join existing diagnostic cases to selected model predictions by sgg_code and date (one-to-one). Values in µg/m³.'}]
    }]})
    write_json(out/'verification/sources_receipt.json',receipt)
    write_json(out/'verification/report_checks.json',{'report':fingerprint(path),'notebook':fingerprint(nb),'selected':name,'tables_match_verified_rows':True})
    print(path)


if __name__=='__main__':build()
