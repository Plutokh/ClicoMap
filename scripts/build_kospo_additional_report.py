"""Build the v2 assessment, executed verification notebook and source receipt."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import contextlib
import io
import json
import pandas as pd
from scripts.audit_kospo_additional import ROOT, OUT, save_json
from scripts.build_kospo_report import table


def notebook():
    codes=[
        "from pathlib import Path\nimport json\nimport numpy as np\nimport pandas as pd\nROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap/data/processed/policy_evidence_v2/kospo').exists())\nOUT=ROOT/'clicomap/data/processed/policy_evidence_v2/kospo'\ng=pd.read_csv(OUT/'generation_fuel_month.csv')\ns=json.loads((OUT/'audit_summary.json').read_text(encoding='utf-8'))\nassert len(g)==462 and g.month.nunique()==66\nassert not g.duplicated(['month','fuel_category']).any()\nassert not s['missing_calendar_months']\nprint('66 consecutive months, seven company fuel categories; no physical-unit allocation')",
        "raw=pd.read_csv(ROOT/'clicomap/data/raw/policy_evidence_v2/kospo/generation_by_fuel.csv',encoding='cp949')\nfor label,x in g.groupby('source_fuel_label'):\n    col=label+'발전량(kWh)'\n    assert np.isclose(raw[col].sum(min_count=1),x.generation_kwh.sum(min_count=1))\n    assert raw[col].isna().sum()==x.generation_kwh.isna().sum()\nassert g.generation_kwh.isna().sum()==3\nassert g.capacity_factor.gt(1).sum()==3\nprint(g.loc[~g.activity_status.eq('reported_positive'),['month','fuel_category','activity_status']].to_string(index=False))",
        "a=pd.read_csv(OUT/'generation_reconciliation.csv')\ncoal=a.loc[a.fuel_category.eq('coal')]\nassert len(coal)==3 and coal.comparison_status.eq('rounding_consistent').all()\nassert a.loc[a.fuel_category.eq('small_hydro') & a.year.isin([2020,2022]),'complete_annual_mwh'].isna().all()\nprint(a.comparison_status.value_counts().to_string())\nprint('Agreement of a partial subtotal does not certify missing cells as zero')",
        "v1=pd.read_csv(ROOT/'clicomap/data/processed/policy_evidence_v1/kospo/emissions_long.csv')\nx=pd.read_csv(OUT/'emissions_long.csv')\nassert x.reported_value_kg.equals(v1.reported_value_kg)\nassert x.v1_value_status.equals(v1.value_status)\nchanged=x.loc[x.value_status.eq('historical_fuel_measurement_unresolved')]\nassert len(changed)==536 and changed.reported_value_kg.gt(0).sum()==283\nassert changed.reviewed_value_kg.isna().all()\nassert x.value_status.eq('positive_conflicts_with_published_scope').sum()==1\nassert not x.policy_effect_eligible.any()\nprint('Historical fuel correction retains all raw values and leaves measurement/date verification unresolved')",
        "r=pd.read_csv(OUT/'emissions_reconciliation_latest.csv')\nassert len(r)==12 and (~r.within_integer_rounding).sum()==5\nraw_totals=x.assign(year=x.month.str[:4].astype(int)).groupby(['year','pollutant']).reported_value_kg.sum()/1000\nfor row in r.itertuples():\n    assert np.isclose(row.raw_reported_tonnes,raw_totals.loc[(row.year,row.pollutant)])\no=pd.read_csv(OUT/'emissions_report_vintage_overlap.csv')\nassert len(o)==6 and o['equal'].all()\nprint(r.loc[~r.within_integer_rounding,['year','pollutant','raw_reported_tonnes','report_tonnes','difference_pct']].to_string(index=False))",
        "p=pd.read_csv(OUT/'coal_descriptive_panel.csv')\nassert len(p)==198 and not p.duplicated(['month','pollutant']).any()\nassert p.reported_units.eq(12).all()\nassert np.allclose(p.conditional_reported_kg_per_mwh,p.reported_emissions_kg/(p.generation_kwh/1000))\nassert not p.scope_equivalence_verified.any() and not p.policy_effect_eligible.any()\npolicies=json.loads((OUT/'additional_policy_evidence.json').read_text(encoding='utf-8'))\nassert all(c['actual_operation_date'] is None and not c['policy_effect_eligible'] for c in policies)\nprint('198 descriptive coal records; actual policy start and unit activity gates remain closed')"
    ]
    cells=[dict(cell_type='markdown',metadata={},source=['# 남부발전 추가 자료 검증 v2\n공개 자료의 수치 대조·과거 연료 분류 수정. 인과효과 추정 노트북이 아니다.'])]
    namespace={}
    for i,code in enumerate(codes,1):
        stream=io.StringIO()
        with contextlib.redirect_stdout(stream):exec(compile(code,f'<kospo-v2-{i}>','exec'),namespace)
        cells.append(dict(cell_type='code',metadata={},source=code.splitlines(keepends=True),execution_count=i,
            outputs=[dict(output_type='stream',name='stdout',text=stream.getvalue().splitlines(keepends=True))]))
    save_json(ROOT/'docs/notebooks/KOSPO_ADDITIONAL_VALIDATION_2026-09-13.ipynb',dict(cells=cells,nbformat=4,nbformat_minor=4,
        metadata={'kernelspec':{'display_name':'Python 3','language':'python','name':'python3'},'language_info':{'name':'python','version':sys.version.split()[0]}}))
    return len(codes)


def main():
    s=json.loads((OUT/'audit_summary.json').read_text(encoding='utf-8'))
    e=pd.read_csv(OUT/'emissions_reconciliation_latest.csv')
    bad=e.loc[~e.within_integer_rounding,['year','pollutant','raw_reported_tonnes','report_tonnes','difference_tonnes','difference_pct']].round(3)
    bad.columns=['연도','물질','월 원본 합계(t)','보고서(t)','차이(t)','차이(%)']
    q=pd.read_csv(OUT/'activity_quality_exceptions.csv')
    q=q.loc[~q.activity_status.eq('reported_zero'),['month','fuel_category','generation_kwh','capacity_factor','activity_status']].round(6)
    count=notebook()
    report=f'''# 남부발전 추가 자료 수집·교차 검증

2026-09-13 · P0 추가 증빙 검수 및 P1 회사 단위 활동량 준비 · v2

**공개 월별 발전량을 실제 확보했고, 연차보고서와 원본 배출량을 대조했다. 회사·연료별 활동량 분석은 진전됐지만, 호기별 정책효과 검증은 아직 진입 조건을 충족하지 못했다.** `policy_effect_validated=False`를 유지한다. 기존 예측모형의 정확도나 정책효과 신뢰구간이 개선되었다는 결과는 아니다.

## 확보한 자료와 사용할 수 있는 범위

| 추가 확보·확인 | 내용 | 사용 범위 |
| --- | --- | --- |
| 남부발전 전원별 발전실적 CSV | 2020-01~2025-06, 66개월×7전원=462행으로 정규화 | 회사·전원·월 발전량(kWh)과 설비용량(kW). 호기별 발전량 아님 |
| 남부발전 작성 2023·2024 지속가능경영보고서 | 59·83 PDF쪽, 공개 KSA 사본 원문 저장 | 2020~2023 물질별 배출 총계18개 출처별 셀, 2020~2022 발전량 비교21건, 연료·설비 개선 증빙 |
| 발전실적 API 접근 시험 | 인증키 없는 1건 요청에 HTTP401 | 스키마만 확보된 상태. 실제 호기별 일자료는 미수집 |
| 연료도입 API 설명·스키마 | 회사 월별 연료 도입량; 호기 필드 없음 | 도입량은 실제 연소량과 다르므로 호기별 소비량 대체 불가 |
| 대기환경 공개시스템 | 배출량 페이지, 배출농도 페이지·공개 JS 보존 | 배출농도는 실시간 잠정자료 안내. 살펴본 화면에 과거 정책·정비 로그 없음 |

[전원별 원본 메타데이터](https://www.data.go.kr/data/15119363/fileData.do), [2023 보고서 원문](https://ksaesg.or.kr/pop_file_download.php?img_type=img_list&no=1230&target=display), [2024 보고서 원문](https://ksaesg.or.kr/pop_file_download.php?img_type=img_list&no=1721&target=display), [연료도입 API](https://www.data.go.kr/data/15125322/openapi.do), [공개 대기환경](https://air.kospo.co.kr/density/).

자료는 출처 URL·수집시각·SHA256과 함께 별도 v2 폴더에 보존했다. 다운로드 성공과 자료 적합성은 다르다. 최신 보고서 공식 링크는 다운로드 실패, 환경 상세 페이지는 잘린 HTML이며 근거로 쓰지 않았다. 한국가스공사2024 보고서도 수집·검색했지만 남제주 호기별 연료 전환일을 확인하지 못했다. 회사명을 혼동하기 쉬운 남동발전·합성 자료는 제외했다.

## 월별 발전량 검수

- 월 키 누락·중복0건, 설비용량 결측0건. 발전량 결측 **3건**은 그대로 유지했다. 2025년은6월까지만 있어 연간값으로 사용하지 않는다.
- 발전량 / (설비용량×해당 월 달력시간)으로 계산한 이용률이100%를 넘는 기록 **3건**을 발견했다. 증설 시점·용량 집계 기준·발전량 범위의 차이 가능성이 있어 오류 원인을 확정하지 않았다. 비율을100%로 잘라내지 않았다.
- 소수력2024-05의 원보고0은 결측과 구별했다. 개별0이 실제 정지였는지는 확인되지 않았다.

{table(q)}

2023보고서 PDF53쪽(인쇄100~101쪽)의 MWh를 월 CSV의 kWh/1000과 대조했다. **석탄2020~2022 세 해 모두 반올림 범위에서 일치**한다. 복합은 보고서 LNG+유류의 합과 비교했다. 독립적으로 반올림된 두 정수의 합이므로 허용 범위를1MWh, 다른 단일 셀은0.5MWh로 뒀다. 이 기준은 표시 정밀도 검사이며 정책 검증 기준이 아니다.

21건 중 일반 비교에서 반올림 일치12건, 중유↔바이오의 잠정 범주 대응3건, 결측 월이 있는 소수력2건, 설비용량 분모 검토가 필요한 연료전지2건, 태양광 차이2건이다. 태양광2020년 차이는+0.524MWh로 경계에 가깝고, 2021년은+5.930MWh다. 중유와 바이오는 합계가 유사해도 물리 호기 대응이 확정된 것은 아니다. 소수력의 부분합이 보고서와 일치하더라도 결측을0으로 바꾸지 않는다.

하동+삼척 배출 원보고 합계와 회사 석탄 발전량을 월 단위로 연결한 **198행(66개월×3물질)**도 만들었다. 매월 보고호기 라벨12개가 연결되고 키 중복은 없다. `conditional_reported_kg_per_mwh`는 두 사업장 원보고 배출량/회사 석탄 발전량의 조건부 기술통계다. 혼소·보조배출구·계측범위·총발전/송전 분모의 완전한 동등성은 미확인이다. **하동 단독 또는 호기별 원단위로 해석하거나 정책 감축계수로 투입하지 않는다.** [공식 배출량 화면은 석탄 범위를 하동·삼척으로 표시](https://air.kospo.co.kr/discharge/).

## 배출 총계 교차 검증: 불일치5건

월 원본을 회사·연도·물질로 단순 합산하고, 2023보고서 PDF47쪽 및2024보고서 PDF64쪽과 대조했다. 겹치는2021~2022년 **6개 셀은 두 보고서 사이에 일치**했다. 최신 확보 판본을 연도별로 선택한12건 중7건은 정수 톤의 반올림 범위(±0.5t),5건은 범위 밖이다. 아래 차이는 **원본 합계−보고서**이며 분모는 보고서 값이다.

{table(bad)}

특히2023년 먼지는 월 원본321.112t, 보고서294t로 **+9.22%** 차이다. 회사·설비·계측 범위 또는 수정 이력 차이가 원인일 수 있으나 아직 확인되지 않았다. 한 출처에 맞추도록 원본을 보정하거나 보고서가 정답이라고 단정하지 않았다. SOx·NOx·먼지의 합을 PM2.5로 바꾸지 않으며, 연차보고서의 ‘미세먼지 감축’ 홍보 지표도 지역 대기 PM2.5로 해석하지 않는다.

## 기존 v1 해석 수정: 남제주 복합의 과거 경유 사용

2024보고서 PDF36쪽은 배관 공사 지연으로2020년부터 경유를 사용하다 LNG로 전환했다고 설명한다. 2023보고서 PDF28쪽에도 전환 서술이 있다. 따라서 현재의 LNG 설비 분류를 모든 과거 월에 적용했던 v1 분류는 남제주 복합에 적절하지 않다.

v1에서 충돌로 분류했던 양수284건 중 **남제주 복합283건(SOx151·먼지132)은 ‘과거 연료·계측 이력 미확인’으로 재분류**했다. 해당 양수는2020-07~2023-12에 있다. 관련0값253개까지 포함해536개 물질 셀을 같은 이력 검토 대상으로 둔다. 신인천3호기2023-01 먼지154kg **1건은 기존 충돌 상태**다.

이 변경은283건이 모두 정확한 실측값이라고 판정한 것이 아니다. 연료 전환 이후 SOx·먼지0 역시 자동으로 실제 배출0이 되지 않는다. 원보고값19,524개는 모두 유지했고 `v1_value_status`에 이전 분류를 남겼다. `reviewed_value_kg`의 미확인 값도 계속 비워 둔다. 분석에서는 v2를 사용하되 과거 v1 결과는 감사 이력으로 보존한다.

## 정책 증빙과 다음 실행 순서

1. **하동 개선 대상이 1·4·6·7호기로 구체화됐다.** 2023보고서 PDF28쪽은 이 호기들과 삼척1·2호기의 성능 진단·주요 부품 교체를 설명한다. 연간 활동 서술이므로 실제 가동일·공사기간·호기 대응은 아직 없다. 저유황탄·약품·운전 개선이 함께 있어 단일 설비 효과로 바로 분리할 수 없다.
2. **남제주 복합 경유→LNG 전환을 신규 후보로 추가했다.** 기존 남제주 기력 바이오중유 전환과 별개다. 보고서의 약40% 감축은 운영자 주장으로 기록했으며 독립 검증 결과가 아니다. 정확한 전환일·혼합률·가스터빈/보조배출구 대응과 전환 전후 발전량이 필요하다. 보고서 발간연도를 시행연도로 정하거나2024년0값 시작을 전환일로 채택하지 않았다.
3. **다음 실증 진입 작업은 자료 접근과 정의 해소다.** 유효한 공공데이터포털 활용 승인·인증으로 발전실적 일자료를 확보하고 단위 및 호기 코드를 검수한다. 별도로 실제 가동/인수·연료 전환 기록과 정비·급전·혼소 기록을 연결한다. 인증 없는 호출의401을 기록했고 무의미한 재시도는 하지 않았다.
4. **총계5건의 차이와 과거 연료·계측 이력을 해소한 후** 정책 전24개월·후12개월 등 기존 프로토콜 충족 여부를 판단한다. 이 조건을 만족하면 먼저 사업장 물질별 kg/MWh와 정책 전 추세·대조군을 검증한다. 그 뒤 지역 PM2.5 효과를 별도로 평가한다.

지금의 병목은 자료를 더 많이 검색하는 것만이 아니라 **호기별 활동·정책 가동일·집계 정의의 확인**이다. 회사 총계와 실시간 잠정 농도로 이를 대체할 수 없다. 필요한 정확한 필드는 [자료 요청 필드](KOSPO_DATA_REQUEST_FIELDS.md)에 보완했다. 실제 기관 문의·활용 신청은 이번 수집에 포함하지 않았다.

## 재현과 검증

- 수집: `scripts/collect_kospo_additional.py`, 공개 URL 목록 `examples/kospo_additional_sources_v2.json`.
- 검수: `scripts/audit_kospo_additional.py`, 모듈 `clicomap/pipeline/kospo_additional_audit.py`.
- 보고서·실행 노트북 재생성: `scripts/build_kospo_additional_report.py`.
- [실행 노트북](notebooks/KOSPO_ADDITIONAL_VALIDATION_2026-09-13.ipynb): **{count}개 코드 셀 실제 실행**, 원본 합계·결측·키·연료 분류·출처 대조·정책 진입 차단 검산.
- 관련 테스트 **18개 통과(기존10+신규8)**. 테스트 시작 때 Windows WMI 환경 경고가 있었지만 검사는18개 모두 완료했다. 전체 모델 테스트 재실행이나 재학습은 이번 범위가 아니다.
- 원본·출처: `clicomap/data/raw/policy_evidence_v2/kospo/`, 결과·출처 목록·SHA256: `clicomap/data/processed/policy_evidence_v2/kospo/`.

```powershell
.venv-policy/Scripts/python.exe scripts/audit_kospo_additional.py
.venv-policy/Scripts/python.exe scripts/build_kospo_additional_report.py
.venv-policy/Scripts/python.exe -m pytest tests/test_kospo_audit.py tests/test_kospo_additional_audit.py -q
```
'''
    (ROOT/'docs/KOSPO_ADDITIONAL_VALIDATION_2026-09-13.md').write_text(report,encoding='utf-8')
    rows=bad.to_dict(orient='records')
    receipt={'schemaVersion':1,'items':[{'id':'kospo-additional','title':'남부발전 추가 수집·배출 총계 교차 검증','queries':[{
        'id':'emissions-reconciliation','source':{'label':'공식 월 배출 CSV 및 남부발전 작성 2023·2024 ESG 보고서',
        'files':[{'label':'emissions_reconciliation_latest.csv; 12 year-pollutant comparisons'},
                 {'label':'report_emissions_evidence.csv; 18 source-vintage cells with PDF page and SHA256'}],
        'links':[{'label':'월 배출 원본 설명','url':'https://www.data.go.kr/data/15099713/fileData.do'},
                 {'label':'2024 보고서 원문','url':'https://ksaesg.or.kr/pop_file_download.php?img_type=img_list&no=1721&target=display'},
                 {'label':'전원별 발전량','url':'https://www.data.go.kr/data/15119363/fileData.do'}],
        'filters':['2020–2023; latest acquired report edition per year; show five differences outside ±0.5 tonnes'],
        'caveats':['범위·수정 이력 미확인. 차이가 오류의 원인이나 정책효과를 입증하지 않는다.',
                   '남제주 복합 양수283건은 과거 경유 사용 근거로 이력 미확인 상태로 수정. 원본 유지.',
                   '추가 발전량은 회사·전원·월66개월이며 호기별 자료가 아니다.']},
        'rows':rows,'columns':list(bad.columns),'preview':{'kind':'aggregate','note':'표시 반올림 범위를 넘는 배출 총계 차이'},
        'reportingPeriod':'2020–2023','methods':[{'language':'calculation','code':'Group raw reported kg by company, year and pollutant; divide by 1000; subtract report tonnes. Percent = difference / report * 100. Retain all source vintages and unresolved raw values; do not correct totals or estimate causal effects.'}]}]}]}
    save_json(OUT/'sources_receipt.json',receipt)
    save_json(OUT/'report_checks.json',{'executed_notebook_cells':count,'source_reconciliation_passed':True,'policy_effect_validated':False})
    print('Report, six executed notebook cells, and source receipt written.')


if __name__=='__main__':main()
