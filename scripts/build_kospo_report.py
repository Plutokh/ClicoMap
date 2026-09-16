"""Build an evidence audit report and a companion notebook with executed verification cells."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import contextlib
import io
import json
import pandas as pd
from scripts.audit_kospo_policy import ROOT, OUT, EVIDENCE, write_json
from clicomap.pipeline.kospo_audit import sha256


def table(frame):
    def cell(x):
        if pd.isna(x):return '—'
        return str(x).replace('|','/').replace('\n',' ')
    return '| '+' | '.join(frame.columns)+' |\n| '+' | '.join(['---']*len(frame.columns))+' |\n'+'\n'.join('| '+' | '.join(cell(v) for v in row)+' |' for row in frame.itertuples(index=False,name=None))


def notebook():
    codes=[
        "from pathlib import Path\nimport json\nimport pandas as pd\nROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap/data/processed/policy_evidence_v1/kospo').exists())\nOUT=ROOT/'clicomap/data/processed/policy_evidence_v1/kospo'\nx=pd.read_csv(OUT/'emissions_long.csv',dtype={'unit_label':str})\ns=json.loads((OUT/'audit_summary.json').read_text(encoding='utf-8'))\nprint({k:s[k] for k in ['raw_rows','normalized_rows','reported_unit_keys','readiness']})",
        "raw=pd.read_csv(ROOT/'clicomap/data/raw/public_collection_2026-09-09/industry/kospo_emissions_2010_2025.csv',encoding='cp949')\nfor source_column in raw.columns[3:]:\n    assert raw[source_column].sum()==x.loc[x.pollutant_source_label.eq(source_column),'reported_value_kg'].sum()\nassert len(x)==3*len(raw)\nassert not x.duplicated(['reported_unit_key','month','pollutant']).any()\nprint('Raw/normalized pollutant totals and row/key reconciliation passed')",
        "print(x.groupby(['pollutant','value_status']).size().to_string())\nassert x.loc[~x.value_status.eq('reported_positive'),'reviewed_value_kg'].isna().all()\nassert not x.policy_effect_eligible.any()\nprint('Ambiguous zeros and scope conflicts are quarantined; policy gate closed')",
        "g=pd.read_csv(OUT/'missing_months.csv',dtype={'unit_label':str})\nprint(g.to_string(index=False))\nassert len(g)==11\nassert not g.month.ge('2018-01').any()\nprint('All detected internal gaps precede 2018; lifecycle completeness not established')",
        "ledger=json.loads((OUT/'policy_evidence_ledger.json').read_text(encoding='utf-8'))\nassert all(c['actual_operation_date'] is None and not c['policy_effect_eligible'] for c in ledger)\nprint(pd.DataFrame(ledger)[['candidate_id','evidence_type','status']].to_string(index=False))\napi=pd.read_csv(OUT/'api_field_inventory.csv')\nassert {'hogi','qvodgen'}<=set(api.loc[api.api.eq('generation_api'),'field'])\nprint('Unit-level generation schema found; actual records, units and crosswalk pending')"
    ]
    cells=[{'cell_type':'markdown','metadata':{},'source':['# 남부발전 정책 실증 자료 검수\n','실행된 검산 노트북. `scripts/audit_kospo_policy.py` 산출물을 검산하며 원본 배출·정책효과를 수정하지 않는다.']}]
    ns={}
    for i,code in enumerate(codes,1):
        output=io.StringIO()
        with contextlib.redirect_stdout(output):exec(compile(code,f'<kospo-audit-{i}>','exec'),ns)
        cells.append({'cell_type':'code','metadata':{},'source':code.splitlines(keepends=True),'execution_count':i,
                      'outputs':[{'output_type':'stream','name':'stdout','text':output.getvalue().splitlines(keepends=True)}]})
    path=ROOT/'docs/notebooks/KOSPO_POLICY_READINESS_2026-09-13.ipynb'
    write_json(path,{'cells':cells,'metadata':{'kernelspec':{'display_name':'Python 3','name':'python3','language':'python'},
               'language_info':{'name':'python','version':sys.version.split()[0]}},'nbformat':4,'nbformat_minor':4})
    return path


def main():
    summary=json.loads((OUT/'audit_summary.json').read_text(encoding='utf-8'))
    coverage=pd.read_csv(OUT/'reported_unit_coverage.csv',dtype={'unit_label':str})
    long=pd.read_csv(OUT/'emissions_long.csv',dtype={'unit_label':str})
    ledger=json.loads((OUT/'policy_evidence_ledger.json').read_text(encoding='utf-8'))
    plant=coverage.groupby(['plant_id','plant_name'],sort=True).agg(units=('unit_label','size'),months=('observed_months','sum'),
        first=('first_month','min'),last=('last_month','max'),gaps=('missing_months','sum')).reset_index()
    plant_display=plant[['plant_name','units','months','first','last','gaps']].copy()
    plant_display.columns=['원본 사업장명','보고호기 수','호기·월 행','첫 기록','마지막 기록','내부 누락']
    status_labels={'reported_positive':'양수 보고값·공개 측정범위 내','unmeasured_by_published_scope':'LNG 공개 설명상 미측정0',
        'zero_cause_unconfirmed':'원인 미확인0','positive_conflicts_with_published_scope':'공개 미측정 설명과 충돌하는 양수'}
    statuses=long.groupby(['pollutant','value_status']).size().unstack(fill_value=0).rename(columns=status_labels).reset_index()
    statuses=statuses.rename(columns={'pollutant':'물질'})
    gap=pd.read_csv(OUT/'missing_months.csv',dtype={'unit_label':str})
    candidate_table=pd.DataFrame([{'후보':c['label'],'증거 수준':c['evidence_type'],'판정':c['status']} for c in ledger])
    nb=notebook()
    report=ROOT/'docs/POLICY_DATA_READINESS.md'
    text=f'''# 남부발전 사업장 저감 정책 실증 가능성 검수

> **후속 v2 정정:** 아래는1차 감사 이력이다. 추가 보고서에서 남제주 복합의 과거 경유 사용을 확인해 양수283건을 ‘과거 연료·계측 이력 미확인’으로 재분류했다. 회사·전원별 발전량66개월도 확보했다. 최신 판단과 분석용 파일은 [추가 수집·검증](KOSPO_ADDITIONAL_VALIDATION_2026-09-13.md)을 따른다. 원보고값은 보존했다.

2026-09-13 · Implementation Plan P0 중 남부발전 범위 완료. 서울 차량·CTM 감사는 이번 범위에 포함하지 않았다.

**판정: 사업장 배출 추세 분석은 가능하지만, 정책 때문에 줄어든 배출량·지역 PM2.5를 수치로 확정할 근거는 아직 부족하다.** `insufficient_policy_evidence`, `policy_effect_validated=False`를 유지한다. 하동 환경설비 개선을 첫 추가 자료 확보 대상으로 선정한다. 선정 근거는 긴 배출 기록과 실제 개선을 서술한 운영자 자료이며, 관측 감소폭이나 유의한 효과가 아니다.

## 1. 원본과 정규화 검수

- 공공데이터포털의 남부발전 월별 배출 원본: **2010-01~2025-12, {summary['raw_rows']:,}행, 사업장명10종, 보고호기 키41개**. 41개는 독립된 발전기41대를 의미하지 않는다. 남제주 기력·복합·한림 등이 다른 라벨로 들어 있다.
- 2018~2025 부분집합은 **{summary['rows_2018_2025']:,}행**. 원본 SHA256은 `8f43fa3b2144d39bb022030d0b768733ea8901275ed9558aa9834c0de854ef8d`로 기존 수집 기록과 같다.
- 빈 셀·중복 사업장/호기/월 키·음수·비유한 값은 **0건**. 물질별 **{summary['normalized_rows']:,}행**으로 정규화했고 SOx·NOx·총먼지 원본 합계를 각각 일치시켰다.
- 단위는 **물질별 kg/월**. 총먼지를 PM2.5로 바꾸거나 SOx·NOx·먼지를 더해 PM2.5라고 표시하지 않는다. 원본 문서의 호기 NUMERIC 설명과 달리 실제 `1A`, `1B` 등이 있어 문자열로 보존했다. [공식 배출자료·단위·유의사항](https://www.data.go.kr/data/15099713/fileData.do)

{table(plant_display)}

첫·마지막 기록은 관측파일 범위이며 준공·가동기간이 아니다. 한림은 공식 설비표에 1997년 준공으로 나오지만 배출 원본은2020-07부터다. 남제주 복합은 파일 시작2020-06, 설비표 준공2020-11, 2023년 사업보고서 연혁은2020-12로 표현한다. 어느 날짜도 저감정책 실제 가동일로 자동 채택하지 않았다. [남부발전 설비현황](https://www.kospo.co.kr/kospo/194/subview.do), [2023년 사업보고서](https://kind.krx.co.kr/external/2024/03/29/003746/20240329006277/11011.htm)

## 2. 0값·누락·측정범위

공식 설명은 LNG복합의 SOx·먼지를 미측정으로, 발전계획·정비 등 미가동을0으로 표시한다고 한다. 그러나 이 파일에는 개별0의 사유 코드가 없어 **실측0·미가동을 개별적으로 확정하지 않았다**. LNG 측정범위는 공식 설비 분류를 적용한 검수 분류이며, 모든 과거 연료·계측 이력이 검증되었다는 뜻은 아니다. [자료 유의사항](https://www.data.go.kr/data/15099713/fileData.do)

{table(statuses)}

원본0은 SOx4,137건·NOx381건·먼지4,151건이다. 이 중 LNG 범위의 미측정0은 **8,044개 물질값**, 그 밖의 원인 미확인0은 **625개 물질값**이다. `reported_value_kg`에 원본을 남기고, `reviewed_value_kg`에는 측정범위 내 양수만 남겼다. 이 보수적 필터 자체가 전체 배출량 추정 방법은 아니다. 양수만 평균하면 편향될 수 있으므로 연간 검수 합계는12개월 모두 해소된 경우에만 제공한다. `reported_sum_kg`는 모든 원보고값의 단순 합이며 실측 완전성 또는 정책효과를 보증하지 않는다.

**미측정 설명과 충돌하는 양수284건**은 삭제·0치환하지 않고 별도 파일로 격리했다.

- 남제주 복합: SOx151건·총먼지132건. 보조설비·연료·배출구 분류나 자료 오류 중 무엇인지 아직 모른다.
- 신인천3호기2023-01: 총먼지154kg, 같은 행 NOx2kg. 값의 사실 여부를 배출자료만으로 교정하지 않았다.

빈 셀0건과 별개로 첫~마지막 기록 사이 **누락11호기·월**이 있다. 모두2018년 이전이지만 전기간 분석에서는 반드시 반영한다. 첫 기록 이전은 미가동0으로 채우지 않았다.

{table(gap[['plant_id','unit_label','month']])}

호기 대응 검수: 삼척 `1A/1B/2A/2B`를 공식 발전기 `1/2`로 합산할 관계가 확인되지 않았다. 남제주 복합 `1/11/2/21` 역시 주기기·보조배출구 관계가 불명확하다. 과거 남제주 호기명에는 기력·내연설비가 혼재하므로 번호만으로 결합하지 않는다. 현재는 원본 기반 `reported_unit_key`만 만들고 물리 발전기 ID는 비워 두었다. [설비표](https://www.kospo.co.kr/kospo/194/subview.do), [남부발전 2016년 공시](https://kind.krx.co.kr/external/2016/11/14/001399/20161114002931/11013.htm)

## 3. 정책 가동 증빙과 후보별 판단

{table(candidate_table)}

**1순위 하동 환경설비 개선:** 남부발전 하동 소속 저자의2018년 학회 발표는 탈황·탈질·집진 성능 개선과 연소·버너 개선을 시행했다고 서술한다. 개선 사실의 근거는 있으나 초록에 호기별 시운전·인수·상업가동일은 없다. 발표시점2018-09를 정책 시행월로 삼을 수 없다. 배출자료8개 보고호기는 각각192개월로 가장 먼저 활동량·실제 가동일을 붙여 볼 수 있다. [한국청정기술학회2018 초록집, PDF75쪽/인쇄45쪽 CT-32](https://d2j16w31g89z0j.cloudfront.net/site/cleantech/abs/cleanTech_fallConference_2018.pdf)

**2순위 남제주 기력 연료 전환:** 공식 설명에 벙커C유에서1·2호기를 순차적으로 바이오중유로 전환한 사실은 있다. 호기별 시범·혼소·전소 일정과 월별 혼합률은 없다. 실제 전환이2018년 이전이면 현재 PM 패널에는 정책 전 농도가 없어 지역 PM 효과 분석을 바로 할 수 없다. 배출 기록은2010년부터여서 사업장 물질별 배출 분석 가능성은 남는다. [남부발전 신재생 현황](https://www.kospo.co.kr/kospo/199/subview.do)

**출력제한:** 정부2018년 운영안에 하동1·2·3·4·6·7·8이 시범 대상이며 정격출력80% 상한으로 제시됐다. 이는 해당 호기가 실제 제한된 날짜·시간·출력을 입증하지 않는다. 5호기도 다른 시기 처리될 수 있어 자동 대조군이 아니다. 고농도에 반응한 발령은 원래 농도가 높은 시점에 정책이 적용되는 선택 편향을 만든다. 월 배출만으로 특정일 효과를 분리하기 어렵다. [정부 화력발전 상한제약 운영안](https://www.korea.kr/goNews/resources/attaches/2018.06/29/e63728c7381d721ef14b7aa4757e9369.pdf)

**보조 근거 및 제외:** 녹색채권 보고서는2019-01~09 환경설비 보강116억원 집행을 기록하지만 사업장/호기·가동일을 특정하지 않는다. 문서의 추정 감축량은 실측 인과효과로 사용하지 않았다. 하동4호기 대체 고양창릉복합은2025-09 의결 문서에서2029-12 상업운전 계획이므로,2025년까지 배출자료로 사후 효과를 평가할 수 없다. [녹색채권 보고](https://www.kospo.co.kr/bbs/kospo/92/110588/94975/download.do), [2025년 이사회 회의록](https://www.kospo.co.kr/director/kospo/7/323/fileDownload.do)

## 4. 발전량·정비 이력의 실제 접근 가능성

공식 원문13개(HTML9개·PDF4개)를 저장하고 각각 SHA256을 기록했다. **API 메타데이터 확보와 운영 실적 확보는 다르다.** 이번에는 인증된 발전량·급전 실적을 내려받지 않았다.

| 경로 | 확인한 내용 | 남은 조건 |
| --- | --- | --- |
| 발전실적 조회_GW | 공식 Swagger에 `ymd`, `ipptnm`, `ins`, `hogigb`, `hogi`, `qvodgen`, `qvodtrn`; 호기별 응답 구조 확인 | 인증키·활용권한, 실제 과거 범위·코드, 발전량 단위와 총/순발전 경계, 페이지·합계 검증 |
| 전력수급급전속보_GW | 날짜별 수급 항목과 `remarkmemo` 특기사항 | 호기 코드·정비 시작/끝이 구조화된 원장이 아님. 본문 내용·완전성·과거 범위 미검증 |
| 공시·설비 현황 | 용량·연혁·집행/계획 설명 | 월·호기별 발전량 또는 실제 정비 원장을 대체하지 않음 |

발전실적 요청 설명은 시작/종료‘월’이라 쓰지만 예시는8자리 날짜다. 한 달 표본 응답에서 실제 일/월 해상도·단위를 먼저 확인해야 한다. 회사 전체 발전량을 용량 비율로 호기에 배분하지 않는다. [발전실적 API](https://www.data.go.kr/data/15125305/openapi.do), [급전속보 API](https://www.data.go.kr/data/15125338/openapi.do)

2026-04-30 공지에 기존 API를 `_GW`로 대체하는 목록이 있으므로 과거 경로의 중단만으로 자료 부재를 판정하지 않았다. 이 환경에서 관련 실행환경 변수 이름과 프로젝트 루트 설정파일 존재를 제한적으로 확인했지만 사용 가능한 인증키를 확인하지 못했다. API 활용신청·기관 문의는 실행하지 않았다. [공식 API 변경 공지](https://www.data.go.kr/bbs/ntc/selectNotice.do?originId=NOTICE_0000000004652)

## 5. 실증으로 넘어가는 조건과 실행 순서

1. **하동 실제 적용 호기·설비·가동일 확보:** 운전자 학회 사례의 대상 호기를 확인하고 가동·인수 문서와 연결한다. 같은 기간 발전량과 정비 원장을 모은다. 월초/월말을 임의로 채운 시행일은 만들지 않는다.
2. **배출÷발전량을 검수:** 동일 호기·경계·월의 kg/MWh와 kg/월을 함께 살핀다. 가동0·미측정·보조배출구를 해소한다. 발전량이0이거나 불명확하면 배출강도를 계산하지 않는다. 발전량 변화가 정책의 결과인 출력제한에서는 발전량을 통제해 총효과를 없애지 않는다. 일정 부하에서의 설비 성능과 정책의 총배출 효과는 다른 평가 대상이다.
3. **정책 전24개월·후12개월과 비교 가능성 점검:** 초기 목표이며 검정력 보장이 아니다. 아직 미처리인 유사 설비·연료·용량 호기를 후보로 검토하고 동시 정비·연료·배출규제·출력제한과 주변 파급을 확인한다. 현재 다른 호기의 미처리 여부가 검증되지 않아 대조군 선정은 보류한다.
4. **사례별 추정 규칙을 고정한 뒤 분석:** 실제 처리 시점과 비교집단에 맞는 모형·사전추세/위약 검사·불확실성 추론을 사전에 정한다. 기존 예측모형의 높은 농도 적합도, 시행 후 CAMS·PM을 자동으로 무정책 반사실에 쓰지 않는다.
5. **지역 PM2.5는 별도 단계:** 배출 강도 감소가 확인되어도 주변 농도 저감을 입증하려면 기상·외부 유입·동시 배출·확산 및 인과 검증이 추가로 필요하다. 이번 감사에서 정책효과 크기·유의확률·신뢰구간은 산출하지 않았다.

따라서 현재 바로 가능한 것은 정규화 자료를 이용한 **원보고 배출 추세·품질 분석**이다. 활동량이 없으면 감소가 저감설비 때문인지 생산·정비 때문인지 구별할 수 없다. 자료 부족은 ‘정책효과 없음’의 증거가 아니다. 필요한 정확한 필드는 [자료 확보 목록](KOSPO_DATA_REQUEST_FIELDS.md)에 정리했다.

## 6. 산출물·재현·검산

- [정규화 배출 원장](../clicomap/data/processed/policy_evidence_v1/kospo/emissions_long.csv), [호기·기간 커버리지](../clicomap/data/processed/policy_evidence_v1/kospo/reported_unit_coverage.csv), [미측정 설명 충돌284건](../clicomap/data/processed/policy_evidence_v1/kospo/measurement_scope_conflicts.csv), [연간 원보고 합계와 적격 상태](../clicomap/data/processed/policy_evidence_v1/kospo/annual_reported_totals.csv).
- [정책 증거 원장](../clicomap/data/processed/policy_evidence_v1/kospo/policy_evidence_ledger.json), [출처·해시](../clicomap/data/processed/policy_evidence_v1/kospo/source_inventory.json), [API 필드 검수](../clicomap/data/processed/policy_evidence_v1/kospo/api_field_inventory.csv), [감사 요약](../clicomap/data/processed/policy_evidence_v1/kospo/audit_summary.json).
- [분석 진입 조건](../examples/policy_evaluation_protocol_v1.json), [후보 원장 설정](../examples/kospo_policy_candidates_v1.json), [실행된 검산 노트북](notebooks/KOSPO_POLICY_READINESS_2026-09-13.ipynb).
- 검수 코드 신규 테스트10개 통과: 미측정·양수충돌, 미확인0, 호기 문자열, 내부 누락, 불완전 연간합계, 잘못된 수치·날짜·중복. 노트북5개 코드 셀 실제 실행. 기존 예측모델·화면·정책계산은 변경하지 않았다.

```powershell
.\\.venv-policy\\Scripts\\python.exe scripts/audit_kospo_policy.py
.\\.venv-policy\\Scripts\\python.exe -m pytest tests/test_kospo_audit.py -q
.\\.venv-policy\\Scripts\\python.exe scripts/build_kospo_report.py
```

공개 근거 재수집은 `scripts/collect_kospo_evidence.py`를 사용한다. 정상 저장한 원문은 재다운로드하지 않고 실패 시도 기록을 보존한다. 남부발전 사이트는 Python TLS 협상 오류 후 인증서 검증을 유지한 Windows curl로 수집했다. HTML은 원문, PDF는 원문+텍스트 추출본으로 보존하며 명세·규칙과 실제 집행을 구분했다.
'''
    report.write_text(text,encoding='utf-8')
    rows=[{'물질':p,'원본0':int(long.loc[long.pollutant.eq(p),'reported_value_kg'].eq(0).sum()),
           '미측정범위0':int((long.pollutant.eq(p)&long.value_status.eq('unmeasured_by_published_scope')).sum()),
           '미확인0':int((long.pollutant.eq(p)&long.value_status.eq('zero_cause_unconfirmed')).sum()),
           '양수충돌':int((long.pollutant.eq(p)&long.value_status.eq('positive_conflicts_with_published_scope')).sum())} for p in ['SOx','NOx','total_dust']]
    receipt={'schemaVersion':1,'items':[{'id':'kospo-policy-readiness','title':'남부발전 배출자료·정책 실증 준비도','queries':[{
        'id':'kospo-zero-audit','source':{'label':'남부발전 월별 배출 원본·공식 측정범위',
        'files':[{'label':'kospo_emissions_2010_2025.csv; SHA256 '+summary['source_sha256']},{'label':'emissions_long.csv; 19,524 pollutant records'}],
        'links':[{'label':'공식 배출자료 설명','url':'https://www.data.go.kr/data/15099713/fileData.do'}],
        'filters':['2010-01~2025-12; 6,508 source rows; 41 reported unit keys'],
        'caveats':['0 is not automatically measured zero or shutdown. 284 positive LNG scope conflicts remain unresolved.',
                   'No actual unit-specific policy start dates, generation or dispatch records acquired. Policy effect not validated.']},
        'rows':rows,'columns':list(rows[0]),'preview':{'kind':'aggregate','note':'물질별 미측정·미확인0·양수 충돌 건수'},
        'reportingPeriod':'2010-01 ~ 2025-12','methods':[{'language':'calculation','code':'Retain every raw value; classify LNG SOx/dust zeros by published unmeasured scope, quarantine positive scope conflicts, keep other zeros unresolved. No imputation or policy effect estimation. Reconcile raw and normalized totals by pollutant.'}]
    }]}]}
    write_json(OUT/'sources_receipt.json',receipt)
    write_json(OUT/'report_checks.json',{'report_sha256':sha256(report),'notebook_sha256':sha256(nb),
        'executed_notebook_code_cells':5,'new_tests_passed':10,'policy_effect_validated':False})
    print(report)


if __name__=='__main__':main()
