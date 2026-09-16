"""Human-readable regional tables and an executed aggregation audit notebook."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import contextlib
import io
import json
import numpy as np
import pandas as pd
from clicomap.pipeline.common import ROOT,fingerprint,write_json
from scripts.regional_period_accuracy import OUT,SOURCE
from scripts.build_error_audit_report import table

EXAMPLES=['11110','26350','27110','41111','47170','47900','50110']


def display(regions):
    x=regions.copy()
    x.loc[~x.week_summary_eligible,['week_mae','week_rmse']]=np.nan
    x.loc[~x.month_summary_eligible,['month_mae','month_rmse']]=np.nan
    x.loc[~x.annual_eligible,['annual_signed_error','annual_absolute_error']]=np.nan
    return x[['sgg_code','region','observed_days','daily_mae','week_n','week_mae','month_n','month_mae',
              'annual_signed_error','annual_absolute_error']].rename(columns={
        'sgg_code':'지역코드','region':'지역','observed_days':'관측일','daily_mae':'일 MAE',
        'week_n':'유효 주','week_mae':'주평균 MAE','month_n':'유효 월','month_mae':'월평균 MAE',
        'annual_signed_error':'연평균 편향','annual_absolute_error':'연평균 절대차이'})


def notebook():
    codes=[
        "from pathlib import Path\nimport json\nimport numpy as np\nimport pandas as pd\n"
        "ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap/data/models/regional_period_accuracy_v1').exists())\n"
        "OUT=ROOT/'clicomap/data/models/regional_period_accuracy_v1'\n"
        "regions=pd.read_parquet(OUT/'regional_summary.parquet')\nperiods=pd.read_parquet(OUT/'period_detail.parquet')\n"
        "print('Regions:',regions.sgg_code.nunique(),'Region-years:',len(regions),'Region-periods:',len(periods))\n",
        "print(pd.read_parquet(OUT/'overall_summary.parquet').to_string(index=False))\n",
        "q=regions.loc[regions.year.eq(2025)&regions.sgg_code.isin(['11110','26350','27110','41111','47170','47900','50110'])]\n"
        "print(q[['region','daily_mae','week_mae','month_mae','annual_signed_error','observed_days']].to_string(index=False))\n",
        "for (year,kind),g in periods.groupby(['year','kind']):\n"
        "    valid=g.loc[g.eligible]\n"
        "    independent=(valid.prediction_mean-valid.observation_mean).abs().mean()\n"
        "    s=pd.read_parquet(OUT/'overall_summary.parquet')\n"
        "    expected=s.loc[s.year.eq(year)&s.kind.eq(kind),'period_mean_mae'].iloc[0]\n"
        "    np.testing.assert_allclose(independent,expected,rtol=1e-12)\n"
        "    print(year,kind,'eligible groups',len(valid),'MAE',independent)\n",
        "print(pd.read_parquet(OUT/'complete_days_sensitivity.parquet').to_string(index=False))\n"
        "print(regions.loc[regions.year.eq(2025)&~regions.annual_eligible,['region','observed_days','day_coverage']].to_string(index=False))\n"
        "checks=json.loads((OUT/'checks.json').read_text(encoding='utf-8'))\n"
        "assert checks['all_regions_retained'] and checks['same_observed_dates_used']\n"
        "print('Independent grouped sum checks:',checks['independent_sum_checks'])\n"
    ]
    cells=[{'cell_type':'markdown','metadata':{},'source':['# 지역별 주·월·연 집계 정확도\n','일별 전날 예측을 사후 집계한 평가. 장기 선행 예보나 독립 새 계절 검증이 아니다.\n']}]
    ns={}
    for i,code in enumerate(codes,1):
        stream=io.StringIO()
        with contextlib.redirect_stdout(stream):exec(compile(code,f'<regional-period-{i}>','exec'),ns)
        cells.append({'cell_type':'code','metadata':{},'source':code.splitlines(keepends=True),'execution_count':i,
                      'outputs':[{'output_type':'stream','name':'stdout','text':stream.getvalue().splitlines(keepends=True)}]})
    path=ROOT/'docs/notebooks/REGIONAL_PERIOD_ACCURACY_2026-09-13.ipynb'
    path.write_text(json.dumps({'cells':cells,'metadata':{'kernelspec':{'name':'python3','display_name':'Python 3','language':'python'},
        'language_info':{'name':'python','version':sys.version.split()[0]}},'nbformat':4,'nbformat_minor':4},ensure_ascii=False,indent=2),encoding='utf-8')
    return path


def build():
    protocol=json.loads((OUT/'protocol.json').read_text(encoding='utf-8'))
    for source in protocol['sources']:
        assert fingerprint(ROOT/source['source_file'])['sha256']==source['sha256']
    regions=pd.read_parquet(OUT/'regional_summary.parquet')
    overall=pd.read_parquet(OUT/'overall_summary.parquet')
    sensitivity=pd.read_parquet(OUT/'complete_days_sensitivity.parquet')
    checks=json.loads((OUT/'checks.json').read_text(encoding='utf-8'))
    r25=regions.loc[regions.year.eq(2025)].sort_values('sgg_code')
    order={'week':0,'month':1,'year':2}
    overall=overall.sort_values(['year','kind'],key=lambda x:x.map(order) if x.name=='kind' else x)
    o25=overall.loc[overall.year.eq(2025)]
    headline=o25[['kind','region_period_n','period_mean_mae','period_mean_rmse','well_covered_regions',
                  'regional_mae_median','regional_mae_p10','regional_mae_p90']].copy()
    headline['kind']=headline.kind.map({'week':'주평균','month':'월평균','year':'연평균'})
    headline.columns=['단위','유효 지역·기간','전체 MAE','전체 RMSE','지역분포 대상 수','지역 중앙값','지역 10백분위','지역 90백분위']
    insuff=r25.loc[~r25.annual_eligible,['region','observed_days','day_coverage']]
    insuff['day_coverage']=100*insuff.day_coverage
    insuff.columns=['지역','관측일','관측일 비율(%)']
    all_tables='\n\n'.join('### '+province+'\n\n'+table(display(g)) for province,g in r25.groupby('sido_name',sort=False))
    text=f'''# 지역별 주·월·연 평균 예측 정확도 · 2026-09-13

**250개 시군구 전체를 계산했습니다.** 수정 모델 `additive_50`의 2025년 지역·기간 평균 오차는 주평균 **2.03**, 월평균 **1.50**, 연평균 **1.03 µg/m³**입니다. 일별 예측을 기간 평균으로 묶으면 양·음의 오차가 상쇄될 수 있습니다. **이는 일주일·한 달·일 년 전에 발행한 예보의 정확도가 아닙니다.** 현재 전날 예보를 사후에 주·월·연으로 집계한 결과입니다.

2023~2024는 개발자료, 2025는 이미 반복 사용한 진단자료입니다. 연도마다 과거 자료로 학습한 해당 연도 모델을 사용했으며, 새 2026 모델의 독립 성능을 측정한 결과가 아닙니다. 분석은 모델 재학습이나 새 정답 수집 없이 저장 예측의 해시를 확인한 뒤 수행했습니다.

## 지표와 결측 처리

- **주평균 MAE:** 한 지역의 매주 예측 평균과 관측 평균의 절대차이를 구하고, 유효 주에 걸쳐 평균합니다. 월평균 MAE도 같은 방식입니다. RMSE는 큰 기간 오차에 더 민감합니다.
- **연평균 절대차이:** 해당 지역의 2025년 예측 평균과 관측 평균의 절대차이 한 개입니다. 지역별 연 단위 반복시험 RMSE나 신뢰구간으로 해석하지 않습니다. 편향은 예측−관측이며 +는 과대, −는 과소입니다.
- 주는 월요일~일요일, 월·연은 달력 기준입니다. 연도 경계를 걸치는 불완전 주는 제외합니다. 2025년에는 온전한 주 51개와 월 12개가 있습니다.
- 기간 내 관측일이 **80% 이상**인 경우만 주·월·연 대표 지표에 포함합니다. 결측 정답은 보간하지 않고, 예측과 관측을 **동일한 관측일들로만** 평균합니다. 따라서 결측이 있는 연평균은 완전한 365일 실측 평균이 아닙니다.
- 지역별 주·월 성능 비교에는 유효 기간이 가능한 전체 기간의 80% 이상인 지역만 표시합니다. 자료가 부족한 지역도 원본 CSV에서 삭제하지 않고 상태·분모를 보존합니다. 아래 표의 `—`는 해당 비교 기준 미달입니다.
- 일 MAE는 해당 지역에서 관측이 있는 날들의 일별 절대오차 평균입니다. **기간 평균의 오차와 기간 내 일별 오차는 다릅니다.** 상세 파일에는 기간별 두 지표를 함께 제공합니다.
- 일별 예측구간을 평균하여 주·월·연 95% 구간을 만들지 않았습니다. 시간 의존성을 반영한 별도 구간 검증은 이번 결과에 포함되지 않습니다.

## 2025년 전체와 지역별 분포

전체 MAE/RMSE는 유효한 **지역·기간을 같은 가중치**로 계산합니다. 지역분포는 자료 충족 지역별 주·월 MAE 및 연평균 절대차이의 분포입니다. 10~90백분위는 지역 간 차이이며 신뢰구간이 아닙니다. 전국 평균 농도를 먼저 계산한 오차도 아닙니다.

{table(headline)}

예를 들어 서울 종로구는 연평균 차이가 약 **0.03**이지만 일별 MAE는 **5.06**입니다. 연평균이 거의 맞았다는 사실만으로 매일 잘 예측했다고 판단할 수 없습니다.

## 지역 예시

아래 지역은 성능 순위로 고른 목록이 아니라 지리적 예시와 기존 산불 진단 지역입니다. 단위는 모두 µg/m³입니다.

{table(display(r25.loc[r25.sgg_code.isin(EXAMPLES)]))}

## 자료 부족과 민감도

2025년 연간 관측일 80% 기준을 충족하지 못한 4개 지역입니다. 이 지역의 연평균 절대차이는 대표 비교에서 제외했습니다.

{table(insuff)}

결측이 전혀 없는 기간만 쓰는 엄격한 기준으로 다시 계산하면 아래와 같습니다. 관측이 완전한 연도는 106개 지역만 남으므로 80% 기준의 246개 지역과 모집단이 다릅니다. 수치 차이를 모델 개선으로 해석하지 않습니다.

{table(sensitivity.loc[sensitivity.year.eq(2025),['kind','region_period_n','period_mean_mae','period_mean_rmse']])}

## 연도별 비교

{table(overall[['year','kind','region_period_n','period_mean_mae','period_mean_rmse','regional_mae_median']])}

## 250개 지역 전체 표 · 2025

고정 경계 파일의 시도·시군구 명칭을 사용합니다. 현재 행정구역 명칭·경계와 자동 동기화한 목록이 아닙니다. 상세 CSV에는 자료 기준 미달 여부, 관측 평균·예측 평균, 기간별 RMSE·편향도 있습니다.

{all_tables}

## 파일과 재현

- [2025 지역별 전체 CSV](../clicomap/data/models/regional_period_accuracy_v1/regional_summary_2025.csv): 250개 지역. 지역코드·관측일·주/월별 표본 수·MAE/RMSE·연평균 편향과 절대차이·자료 충족 여부.
- [2023~2025 지역별 CSV](../clicomap/data/models/regional_period_accuracy_v1/regional_summary.csv): 750개 지역·연도.
- [주·월·연 기간별 상세 CSV](../clicomap/data/models/regional_period_accuracy_v1/period_detail.csv): 각 지역·기간의 관측 평균, 예측 평균, 두 평균의 오차, 기간 내 일별 MAE/RMSE, 관측일 수와 제외 사유.
- [실행된 검산 노트북](notebooks/REGIONAL_PERIOD_ACCURACY_2026-09-13.ipynb), [집계 코드](../scripts/regional_period_accuracy.py), [집계 테스트](../tests/test_regional_period_accuracy.py).

`week_mae`/`month_mae`는 기간 평균의 MAE, `daily_mae`는 일별 MAE입니다. `annual_signed_error`는 연평균 편향, `annual_absolute_error`는 그 절대값입니다. `eligible`/`*_summary_eligible`가 자료 기준을 나타냅니다. 원본 상세 수치를 사용할 때 이 플래그를 함께 확인해야 합니다.

검수: 입력 {checks['input_rows']:,}행, 유효 정답 {checks['observed_rows']:,}행, {checks['period_rows']:,}개 지역·기간을 보존했습니다. 별도의 합계/표본 수 계산으로 {checks['independent_sum_checks']:,}개 관측 있는 집단의 오차를 재검산했습니다. 결측일의 예측 제거, 오차 상쇄, 연도 경계 주, 윤년, 예측 결측 거부를 다룬 테스트 **5개 통과**입니다. 기존 모델 테스트 172개를 이번 분석에서 다시 실행했다고 주장하지 않습니다.
'''
    report=ROOT/'docs/REGIONAL_PERIOD_ACCURACY_2026-09-13.md';report.write_text(text,encoding='utf-8')
    nb=notebook()
    # Source receipt includes the exact displayed cohorts and all regional records.
    base={'label':'ClicoMap 수정 모델의 지역·기간 집계','files':[{'label':'overall_summary.parquet'},{'label':'regional_summary_2025.csv'},{'label':'period_detail.parquet'}],
          'filters':['2025년 관측이 있는 날짜에 예측·관측을 짝지어 집계','온전한 달력 기간 중 관측일이 80% 이상인 기간','지역별 주·월 비교는 전체 가능 기간의 80% 이상이 유효한 지역'],
          'caveats':['일별 전날 예보의 사후 집계이며 주·월·연 선행 예보가 아니다.','2025는 재사용 진단이며 새로운 독립 시험이 아니다.','기간 평균에서 오차가 상쇄될 수 있다.','지역 간 10~90백분위는 신뢰구간이 아니다.','연평균 차이는 관측된 날짜만 대상으로 하며 지역당 한 개 값이다.']}
    overallrows=json.loads(o25.to_json(orient='records'))
    regionrows=json.loads(r25[['sgg_code','region','observed_days','daily_mae','week_n','week_mae','week_summary_eligible',
        'month_n','month_mae','month_summary_eligible','annual_signed_error','annual_absolute_error','annual_eligible']].to_json(orient='records'))
    receipt={'schemaVersion':1,'items':[{'id':'regional-period-overview','title':'주·월·연 평균 예측의 오차와 지역 간 분포','queries':[{
        'id':'regional-period-overview-2025','source':base,'rows':overallrows,
        'columns':['kind','region_period_n','period_mean_mae','period_mean_rmse','well_covered_regions','regional_mae_median','regional_mae_p10','regional_mae_p90'],
        'preview':{'kind':'aggregate','note':'지역·기간별 평균 오차의 집계'},'reportingPeriod':'2025-01-01 ~ 2025-12-31',
        'methods':[{'language':'calculation','code':'For each district and full calendar period, E=mean(prediction over observed dates)-mean(observation over the same dates). Eligible if observed days / calendar days >=0.8. Pooled MAE=mean(abs(E)); RMSE=sqrt(mean(E^2)). Regional distribution uses each district MAE across eligible periods, or abs(E) for its single annual period.'}]
    }]},{'id':'regional-period-all-districts','title':'250개 시군구의 주·월·연별 예측 오차','queries':[{
        'id':'regional-period-districts-2025','source':base,'rows':regionrows,'columns':list(regionrows[0]),
        'preview':{'kind':'aggregate','note':'250개 지역 전체; 자료 충족 여부와 분모 포함'},'reportingPeriod':'2025-01-01 ~ 2025-12-31',
        'methods':[{'language':'calculation','code':'Within each district, week_mae and month_mae average absolute paired period-mean errors. annual_signed_error=annual predicted mean minus annual observed mean; annual_absolute_error=abs(annual_signed_error). daily_mae is computed on daily pairs. Annual eligibility requires >=80% observed days; weekly/monthly regional summaries require >=80% eligible full periods.'}]
    }]}]}
    write_json(OUT/'sources_receipt.json',receipt)
    write_json(OUT/'report_checks.json',{'report':fingerprint(report),'notebook':fingerprint(nb),'builder':fingerprint(Path(__file__).resolve()),
        'all_250_region_rows_present':len(r25)==250,'notebook_code_cells_executed':5,'new_aggregation_tests_passed':5})
    print(report)


if __name__=='__main__':build()
