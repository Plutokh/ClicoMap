# 🌫️ ClicoMap

대한민국 시군구의 PM2.5 관측과 **전기차 전환·대형 사업장 배출저감의 지역별 공간확산 시나리오**를 보여 주는 Streamlit 프로젝트입니다.

> 2026-09-08: 실제 AirKorea·CAPSS 적재와 지역 정책 시나리오 엔진을 구현했습니다.
> **검증된 정책효과 예측모델은 아직 아닙니다.** 기상·정책 실적 확보 전에는 배출변화와 공간 영향지표만 계산합니다. PM2.5 변환계수를 직접 넣은 결과는 가정 기반입니다. 기존 BAU 전망과 SHAP·모델비교 지표는 여전히 mock입니다.

## 빠른 시작

저장소 루트에서 실행합니다. 현재 작업 환경에는 `.venv-policy`를 준비했습니다. 새 환경에서는 Python 3.12 이상을 사용합니다.

```powershell
python -m venv .venv-policy
.\.venv-policy\Scripts\python.exe -m pip install -r requirements-policy.txt
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline capss
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline spatial
.\.venv-policy\Scripts\python.exe -m streamlit run clicomap/app.py
```

원본 자료는 Git에 포함되지 않습니다. CAPSS 원본이 없으면 시나리오 화면에 준비 안내가 표시됩니다. 원본 배치·PM 적재·학습·품질검사 명령은 [로컬 실행 가이드](docs/LOCAL_PIPELINE.md)를 참고하세요.

## 구현 상태

| 영역 | 현재 상태 |
|---|---|
| 시군구 경계 | 저장소의 고정 경계 250개. 현재 행정구역 전체와 자동 동기화하지 않음 |
| AirKorea | 2018~2025 월별 XLSX 96개 적재. 730,500개 지역·일 중 683,730개에 유효 관측 |
| 관측 품질 | 도시대기만 사용, 측정소별 18시간 기준, 결측 유지, 코드·주소 기반 행정명 변경 대응, 원본 SHA256 기록 |
| CAPSS | 2018~2023 6개 파일, 18,371개 지역·부문·연도 행. 시군구 250개 매핑, 바다 6행은 별도 보존 |
| 공간 계산 | 인접성·거리·풍향 기반 가중치, 자기효과 제외, 무풍·기상 결측 시 거리 대체 |
| 지역 정책 UI | 두 정책, 복수 시군구, 기간·강도·도입 기간, 지도·월말 비교·CSV/JSON 저장 |
| ERA5 | KST 월별 CSV 내보내기·경계 SHP ZIP 생성·적재 검증 코드 준비. 실제 EE 실행은 사용자 계정 필요 |
| ASOS 대안 | 시간자료·QC·관측소 좌표 적재, U/V 변환·거리 보간, 선택적 공식 일강수 보완 코드 준비 |
| 기준선 회귀 | 시군구 고정효과·기상·계절 선형회귀, 시간/지역 보류 검증·모델 저장 구현. 실자료 학습 미실행 |
| 정책 진단 | 단일 공통 시행월 이벤트 스터디·시간/지역 위약검정 구현. 다중 시행시점·연속 정책강도·인과 검증은 미완료 |
| 정책 실적·차량·사업장 | 근거 자료 확보 필요. 시도 차량 총량을 시군구로 임의 배분하지 않음 |
| 테스트 | 데이터·계산·회귀·Streamlit 흐름 자동검사. 합성 검증자료는 테스트 안에서만 사용 |

상세 완료 기준과 남은 작업: [ImplementationPlan.md](ImplementationPlan.md). 실제 처리량·검증 결과: [구현 보고서](docs/IMPLEMENTATION_STATUS_2026-09-08.md).

## 화면에서 할 수 있는 일

- **관측:** 새 일별 패널이 있으면 실제 자료의 연평균을 사용합니다. 연간 유효일 75% 미만은 결측입니다. 이는 프로젝트 품질 기준이지 공식 인증 통계가 아닙니다.
- **전망:** 기존 시연용 BAU입니다. 실제 관측을 적재해도 예측모델이 실모델로 바뀌지는 않습니다.
- **시나리오:** 지역별로 정책을 여러 개 추가하고 배출변화·주변 영향지표를 비교합니다. 감응계수를 가정한 경우에만 직접·주변·합계 ΔPM2.5와 가정 범위를 표시합니다.

전기차는 도로이동 부문 배출량을 기준으로 합니다. 차량 수 비율은 운행량·차종·배출원단위를 반영한 배출 비율과 같지 않으므로 적용 비중·실현율을 별도 가정합니다. 비배기 먼지와 발전소 간접 배출까지 제거한다고 해석하면 안 됩니다.

사업장은 에너지산업 연소·제조업 연소·생산공정 합계를 **후보 부문 배출량**으로 사용합니다. 이는 TMS 대상 대형 사업장만의 배출량이 아닙니다. 실제 대상 시설의 배출 비중 확인 전에는 부문 단위 탐색 시나리오입니다.

## 앞으로 필요한 자료

| 자료 | 받을 방법·최소 내용 | 연결 방법 |
|---|---|---|
| ERA5 기상 | [Earth Engine 안내](scripts/earth_engine/README.md): 경계 ZIP 업로드 후 2024년 1월부터 시험, 이후 2018~2025 전체 월 내보내기 | `python -m clicomap.pipeline weather <CSV 파일들>` |
| ERA5 대체 기상 | [기상청 ASOS](https://data.kma.go.kr/data/grnd/selectAsosRltmList.do?pgmNo=36): 시간 기온·습도·현지기압·풍속·풍향·강수·QC와 관측소 좌표, 필요시 일강수 | [좌표 양식](examples/asos_stations.template.csv)과 `asos` 명령 |
| 전기차 실적 | [무공해차 통합누리집](https://www.ev.or.kr/) 및 지자체 결산·성과보고서의 실제 출고/지급 실적, 지역·기간·차종·출처 | [정책 양식](examples/policy_registry.template.csv)에 정리 후 `policies` 명령 |
| 차량 분모 | [KOSIS](https://kosis.kr/) 자동차등록현황의 시군구·연료·차종·연도별 등록대수 | 원본 확보 후 시군구 단위와 표 구성을 확인하여 연결 |
| 사업장 | [CleanSYS](https://cleansys.or.kr/) 및 환경정보 공개자료의 사업장·배출구·물질별 실제 배출량, 주소/좌표, 저감시설 시행일·실적 근거 | 시설 ID·물질·실적·근거를 정책 양식에 기록. 먼지와 PM2.5 구분 |

공고 예산을 실제 출고 대수나 감축량으로 바꾸어 적지 않습니다. 계정·API 키는 Git이나 채팅에 넣지 않습니다. 정책 CSV의 `verified`는 사용자가 근거를 확인했다는 뜻이며, 통계적으로 정책효과가 검증되었다는 뜻이 아닙니다.

## 선형회귀와 공간확산

예측용 기준선과 정책효과 진단은 분리합니다.

```text
기준선 PM(i,t) = 지역 절편(i) + β·기상(i,t) + 추세·연간 주기·주말 + 오차

감축 ΔE(j,t) = −기준 부문 배출량 × 전환/감축률 × 적용 비중 × 실현율 × 도입 비율

주변 영향지표(i,t) = Σ[j≠i] W[j,i,t] × ΔE(j,t)
가정 ΔPM(i,t) = θ × ΔE(i,t) + θ × 주변 파급 비율 × 주변 영향지표(i,t)
```

`W[배출지역, 수용지역]`이므로 코드의 주변 계산은 `W.T @ ΔE`입니다. 자기 자신을 제외하고 행 합 1(고립 지역 0)로 정규화합니다. 이는 공간 영향지표이며 화학수송모델이나 대기 질량보존식이 아닙니다.

기준선 회귀는 2025년을 보류하고 그 이전 자료만으로 표준화·학습합니다. 시군구·월 평균 기준모델과 RMSE/MAE를 비교하고 지역 홀드아웃도 저장합니다. **관측 기상으로 검증한 성능은 기상 조건부 사후 예측 성능**이며, 미래 기상 예보까지 포함한 성능이 아닙니다. CAPSS·차량·국외 유입 통제를 포함한 완성형 모델은 후속 검증 대상입니다.

정책 진단에는 지역·날짜 고정효과를 사용하지만, 미관측 미래 날짜의 고정효과를 예측에 재사용하지 않습니다. 날짜마다 전국 공통인 국외 유입 변수는 날짜 고정효과에 흡수되므로 독립 계수로 함께 추정할 수 없습니다. 현재 진단 코드는 탐색용이며 추정 계수를 시나리오 화면에 자동 연결하지 않습니다.

감응계수 `θ`가 없으면 ΔPM은 빈칸입니다. 직접 입력한 낮음/기준/높음 범위는 **가정 범위이지 신뢰구간이 아닙니다.** 모델 검증·배출 자료·공간가중치 민감도 평가 전에는 `assumption_only` 상태를 유지합니다.

## 프로젝트 구조

```text
clicomap/
  app.py                         Streamlit 진입점
  dashboard/regional_policy.py   새 지역 정책 화면
  scenarios/regional.py          배출·공간확산 엔진 (mock 계수와 분리)
  pipeline/                      원본 적재, 공간 계산, 기상 대안, 회귀·진단·SQL 카탈로그
  data/static/sgg.geojson         고정 시군구 경계
  data/processed/                새 Parquet·품질 보고서·DuckDB (Git 제외)
  data/models/                   실제 학습 후 모델·검증 보고서 (Git 제외)
  data/earth_engine/             업로드용 SHP ZIP (Git 제외)
  mock/                          기존 시연용 자료·계수
DB/                              기존 스키마·카탈로그 설계 (보존)
scripts/earth_engine/            KST 월별 내보내기
tests/                           계산·데이터 계약·앱 흐름 테스트
examples/                        사용자 입력 CSV 양식
docs/LOCAL_PIPELINE.md            설치·자료 연결·재현 절차
ImplementationPlan.md            구현 단계·수락 기준·남은 계획
```

기존 혼합 관측 parquet와 사용자의 원본은 덮어쓰지 않습니다. 새 일별 자료용 DuckDB는 기존 DB와 별도로 생성합니다.

## 검증

```powershell
.\.venv-policy\Scripts\python.exe -m pytest -q
.\.venv-policy\Scripts\python.exe clicomap/smoke_test.py
node --check scripts/earth_engine/export_era5_sgg_daily.js
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline audit
```

EE 검증은 로컬 JavaScript 구문검사까지입니다. 실제 서버 계산·Drive 내보내기는 인증된 사용자 환경에서 확인해야 합니다.

## 한계와 다음 단계

현재 결과는 관측 기반 배출 시나리오 도구의 기반이며 정밀 정책효과 예측의 완성본이 아닙니다. 측정소 대표성, 행정경계 변동, ERA5 격자/ASOS 보간, 정책 선택 편의, 주변 지역의 비교군 오염, 2차 생성 미세먼지와 배출고도 미반영이 주요 한계입니다.

다음 순서는 기상 확보 → 기준선 실제 학습 → 정책 실적·차량·시설 결합 → 정책강도·공간항 추정 → 사전추세·위약·민감도·시간/지역 검증 → 검증된 계수만 UI 연결입니다. XGBoost·Prophet·Stacking, 비용 환산, LLM 정책 파서는 그 이후에 평가합니다.

기존 연구 기록: [2026-05-27 보고서](docs/REPORT_2026-05-27.md), [expected_sign 프로토콜](docs/expected_sign_protocol.md).

## 이용

연구·교육 목적 프로젝트입니다. 사용 시 저장소 출처를 표기하고 원본 데이터 제공기관의 이용 조건을 별도로 확인해 주세요.
