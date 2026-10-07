# 🌫️ ClicoMap

대한민국 시군구의 PM2.5 관측을 살펴보고, 같은 조건에서 지역별 저감대책의 기준·A·B안을 비교하는 Streamlit 프로젝트입니다.

**사용 흐름:** 내 지역·기간 → 비교 기준 → 대책·규모 → 계산·결과 비교 → JSON 저장·재열기 / HTML·CSV 보고.

## 시작하기

Python 3.12 이상에서 저장소 루트를 작업 폴더로 사용합니다.

```powershell
python -m venv .venv-policy
.\.venv-policy\Scripts\python.exe -m pip install -r requirements-policy.txt
.\.venv-policy\Scripts\python.exe -m streamlit run clicomap/app.py
```

원자료·가공 패널·학습 모델은 Git에 모두 포함되지 않습니다. 자료가 없는 기능에는 준비 안내가 표시됩니다. [새 환경 복원](docs/GITHUB_HANDOFF.md)과 [로컬 파이프라인](docs/LOCAL_PIPELINE.md)을 확인하세요.

2026-09-30 점검에서 기존 2020년 CAPSS 본문이 2019년과 동일한 오류를 확인했습니다. 공식 자료로 별도 보정본과 산업 정책 자료 연결표를 만들었습니다. 앱 기본 입력의 2020년 값은 아직 교정 전입니다. [산업 자료 보완 결과·재현 명령](docs/INDUSTRIAL_DATA_READINESS_2026-09-30.md)을 먼저 확인하세요.

CAPSS 원본을 준비한 뒤 배출 계획용 입력을 생성합니다.

```powershell
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline capss
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline spatial
```

농도 변화 연구용 화면에는 별도의 [충남 반응곡선 번들](docs/POLICY_RESPONSE_SELF_CONTAINED_2026-09-13.md)이 필요합니다. 날씨 수집은 `requirements-weather.txt`, 공개 반응자료 수집은 `requirements-policy-response.txt`를 추가 설치합니다. UI 기본 의존성은 `clicomap/requirements.txt`, 연구·테스트 의존성은 `requirements-policy.txt`에서 관리합니다.

## 기능과 해석 범위

| 화면 | 제공하는 기능 | 해석 범위 |
| --- | --- | --- |
| 정책 비교 · 농도 변화 연구용 | 충남 Industry 0~30% 감축의 기준/A/B와 17개 시도 변화 비교 | 대표 4개월의 공개 모형 보간. 완전한 연평균·실제 정책효과 검증은 아님 |
| 정책 비교 · 장기 저감 계획 | 전기차 확대·사업장 저감시설의 연도별·누적 감축량, A/B 비교 | 재고 다음 해부터 5개 연도 이내. 도입 완료 후 효과 유지, 농도 변화 미산출 |
| 정책 비교 · 단기 저감 실행 | 차량 2부제·일시 가동제한의 시행 달력, 준수율, 일별·기간 감축량 | 평가 최대 30일. 연간 배출량의 일별 균등 배분, 공휴일 직접 제외, 농도 변화 미산출 |
| 관측 | 고정 경계 250개 지역의 연도별 평균·유효일·결측 상태 | 보유 관측일만 평균. 유효일 75% 미만도 표시하며 일수를 함께 제공 |
| 예시 전망 | 2024년 기준의 시연용 BAU | 실제 미래 예보가 아니며 학습 모델과 자동 연결되지 않음 |
| 배출량 연구 | 태안 호기별 다음 달 NOx·SOx 진단, 과거 가정 발전계획의 조건부 배출량·구간 | 자료 최신성·정확도·독립 검증 미충족으로 현재 시점 운영 예측 차단 |

CAPSS에 이미 포함된 정책을 추가 감축으로 중복 등록하지 않습니다. 기준/A/B는 독립적인 전체 계획이며 공통 재고·활동량·기상 조건을 사용합니다. 날짜별 바람이 없으면 거리 가중치로 대체합니다. 주변 영향지표는 실제 이동 질량이나 농도가 아니며 국외 유입량은 정량 추정하지 않습니다.

차량 비율·시설 적용 비중·실현율은 근거 또는 명시적 가정이 필요합니다. 정책 비교, 관측 기반 예측 연구, 사후 인과효과 진단은 서로 구분합니다. 자세한 설명은 [화면 사용법](docs/UI_GUIDE.md)과 [계산 단위·범위](docs/IAM_POLICY_ADAPTATION.md)에 있습니다.

**정책 묶음 구성**에서 기존 대책을 한 A/B안에 여러 개 담고 함께 비교할 수 있습니다. 펼쳐진 정책 카드에서 개별 수정·삭제·다른 안으로 복사하고, 공유 일정표로 시행일을 확인합니다. 단기는 평가기간 범위 달력과 7/14/30일 버튼, 정책별 시행일 달력을 사용합니다. 복합 배출량은 기존 계산 규칙을 따르며 같은 대상의 중복 실행량·부문 목표는 차단합니다. 복합 농도 반응의 검증 범위는 늘어나지 않습니다.

단기 화면의 **도로이동 NOx A/B 분석**을 켜면 한 시군구의 차량 운행제한 A/B에
평일·주말·직접 입력한 공휴일·월별 활동 패턴을 적용할 수 있습니다. 전체 연도 질량을 보존하며,
준수율 낮음/기준/높음 비교와 B안 준수율 동률 전환점을 제공합니다.
패턴과 범위는 입력 가정이며 실측 효과·예측 확률구간이 아닙니다.
[구현 계획·지원 범위·사용법](docs/ROAD_NOX_AB_COMPARISON.md)을 확인하세요.

장기·단기의 **예산·운영 제약과 비금전 효과**에서 공공 지출 한도·최소 감축량·운행제한 예정일을
입력하면 A/B의 충족 여부와 자료 부족을 구분합니다. 결과는 배출 t·건강 회피건수 중심으로 볼 수 있으며,
계산 재료와 처리 과정도 펼쳐 확인합니다. **과거 X/Y 리플레이**는 관측 농도와 같은 날짜 기상을 함께 보여줍니다.
[피드백 반영 내용과 검증 범위](docs/FEEDBACK_UPDATES.md)에 사용법과 후속 연구 조건을 정리했습니다.

단기 NOx의 **예산 안에서 가능한 정책 후보 탐색**에서 예산·최대 제한일·최소 감축 목표와
비용·준수율·시행일 가정을 입력하면 조건에 맞는 후보를 비교하고 선택한 두 후보로 A/B를 교체할 수 있습니다.
탐색 기록은 CSV·JSON으로 내려받습니다. [화면 사용법과 계산 범위](docs/ROAD_CANDIDATE_EXPLORER.md),
[추가 공식 자료 확보와 모델 연결 조건](docs/ROAD_MODEL_INPUTS_2026-10-07.md)을 확인하세요.

후보의 예산 초과·목표 미달·자료 부족을 구분하고 조건 완화 대안을 검토할 수 있습니다.
공통 가정 세 조건의 충족 여부, 후보별 조건 여유와 계산 근거, 선택 설명 HTML을 제공합니다.
추가 자료 수집용 빈 CSV 6종도 내려받을 수 있습니다. [조건·근거 안내와 수집 형식](docs/ROAD_DECISION_EXPLANATIONS.md).

장기·단기는 별도 계획으로 유지하며 혼합 계획은 후속입니다. 신규 계획은 JSON v5로 저장합니다. 기존 v3/v4는 호환 화면에서 열거나, 정책·기간이 맞으면 사용자가 장기·단기 이관을 선택할 수 있습니다. 이관 전 파일은 원문 그대로 보존합니다. 최신 계산에서 상세 HTML과 전체 지역 일별 CSV·계산 조건 ZIP을 받을 수 있습니다. [사용법](docs/UI_GUIDE.md)과 [P4 구현·검증 기록](docs/P4_IMPLEMENTATION_2026-09-20.md)을 참고하세요.

## 코드 구조

| 위치 | 역할 |
| --- | --- |
| `clicomap/app.py` | Streamlit 진입점과 모드 전환 |
| `clicomap/dashboard/` | 계획 입력·파일·결과, 관측/예시 전망, 테마 |
| `clicomap/planning/` | 계획 계약·검증·문서 호환·상태 전환·화면 없는 계산 서비스 |
| `clicomap/reporting/` | 계산 스냅샷의 HTML·CSV 출력 |
| `clicomap/data_access/` | 계획 자료 경로·읽기·버전·관측 집계 |
| `clicomap/scenarios/` | 지역별 배출·짝지은 정책 비교·연구 반응곡선, 기존 mock 계산 |
| `clicomap/pipeline/` | 원본 적재·공간 계산·예측 연구·품질 검증 |
| `clicomap/utils/`, `clicomap/mock/` | 캐시·로더·초기 데이터 생성과 시연용 자료 |
| `scripts/`, `examples/` | 수집·검수·보고 실행 도구와 입력 계약 |
| `tests/`, `DB/` | 회귀 테스트와 DuckDB 스키마·카탈로그 |

`data/raw`, `data/processed`, `data/models`의 로컬 자료와 동결 연구 산출물은 보존합니다. 상세한 저장 범위는 [GitHub 인수인계](docs/GITHUB_HANDOFF.md)를 따릅니다.

프로젝트 import는 `clicomap.*`로 통일합니다. 계획 화면은 조립·입력·상태·결과·계산·자료 모듈로 나누고, 예측 연구의 분할·구간 보정은 `pipeline/research_common.py`에서 공유합니다. [모듈별 책임과 검증 결과](docs/REFACTORING_2026-09-18.md)를 참고하세요.

계획 기능의 새 진입점은 `planning.service.evaluate_plan()`입니다. [계획 모듈 구조와 호출 예시](docs/PLANNING_ARCHITECTURE.md)에서 화면 없는 계산, 별도 자료·출력 경로, 저장 호환과 테스트 위치를 확인할 수 있습니다.

## 검증과 개발 순서

2026-10-01 권장 개발 순서에 따라 발행 시점 계약, 발전량 후보 4종, 동일 배출식 오차 분해, 과거 잔차 구간과 **배출량 연구** 화면을 구현했습니다. 후보가 최근 실적 기준을 넘지 못했고 운영 승인 조건도 통과하지 못했습니다. 다음은 최신 실적·예측 시점의 발전/정비 계획과 독립 검증 자료 보완입니다. [결과·화면 사용·재현 명령](docs/EMISSION_FORECAST_DEVELOPMENT_2026-10-01.md)

2025년 1~6월 태안 월 배출량의 [확장 검증과 다음 우선순위](docs/MODEL_VALIDATION_EXTENSION_2026-09-30.md)를 정리했습니다. 실제 발전량을 입력한 조건부 재현은 개선됐지만, 발전량까지 예측하는 성능은 안정적으로 개선되지 않았습니다. 다음 검증은 예측 시점의 가동·발전량 입력과 별도 기간·사업장으로의 일반화입니다.

보유 관측·기상·CAPSS와 저장 모델의 실제 연결 범위는 [정책 농도 계산 범위 점검](docs/POLICY_CONCENTRATION_CAPABILITY_2026-09-30.md)에 정리했습니다. 과거 관측 연평균은 계산 가능하며, 최신 예측기에는 배출 질량 입력이 없습니다. `scripts/research/audit_concentration_capability.py`로 연간 자료 대조표·정책별 입력 가능 범위·기존 반응곡선 재생을 오프라인으로 확인할 수 있습니다.

정책 비교에서 **농도·인구·건강·편익 평가 자료 → 통합평가 사용**을 켜면 단계별 자료 준비 상태와 계산 결과를 확인할 수 있습니다. 현재 배출 입력에 대응하는 외부 농도모형 결과를 연결하고, 인구가중 노출·연간 건강효과·평가 범위 내 순편익과 가정별 범위를 계산합니다. 국내 적용 계수는 자동으로 채우지 않습니다. [입력 계약·사용법·남은 자료 작업](docs/POLICY_IMPACT_FRAMEWORK.md)과 [합성 실행 예시](examples/impact_demo.py)를 참고하세요. 기존 대표 4개월 연구곡선은 노출까지만 지원합니다.

실사례 기준모델 비교는 `.\scripts\run_case_validation.ps1` 한 번으로 공개 원본 확보·자료 점검·시간 분할 검증·로컬 보고서 생성을 실행합니다. 기존 자료만 쓸 때는 `-Offline`, 등록된 원격 파일 변경을 확인할 때는 `-Refresh`를 붙입니다. 결과는 `tmp/case-validation/`에 저장하며 정책 계수를 자동 승인하지 않습니다. [실사례 자동 검증 사용법](docs/CASE_VALIDATION.md)을 참고하세요.

같은 명령에 태안 일별 발전량 연결, 자료 공개 지연을 가정한 월별 예측 후보 비교, MAE·WAPE·오차 범위별 비율 보고를 포함했습니다. [현재 정확도와 가동량 개선 실험 결과](docs/ACCURACY_ASSESSMENT_2026-09-27.md)에서 측정된 오차와 정책 효과 검증의 한계를 확인할 수 있습니다.

공개 연료·열효율·이용률 자료의 연간/월별 대조와 운전조건별 배출 모델 비교도 자동 실행합니다. [운전자료 수집과 모델 보완 결과](docs/OPERATING_MODEL_ASSESSMENT_2026-09-27.md)에서 입력으로 채택한 자료, 제외 사유와 사전 예측/조건부 재현의 차이를 확인하세요.

```powershell
.\.venv-policy\Scripts\python.exe -m pytest -q
.\.venv-policy\Scripts\python.exe clicomap/smoke_test.py
.\.venv-policy\Scripts\python.exe scripts/benchmark_dashboard.py --runs 3
```

- [코드 최적화 계획·측정·완료 결과](docs/CODE_OPTIMIZATION_PLAN.md): 미사용 화면 제거, 반복 계산·I/O 축소, 남은 구조 개선.
- [화면·import·연구 공통 코드 정리](docs/REFACTORING_2026-09-18.md): 모듈 분리, 경로 규칙, 저장 모델 재생 및 소스 해시 이관.
- [Implementation Plan](ImplementationPlan.md): 제품 기능의 우선순위와 수락 기준. 다음 제품 작업은 V1 사용자 과업·결과 해석 검수입니다.
- [연구·구현 이력](docs/RESEARCH_HISTORY.md): README에서 분리한 과거 성능 수치·자료 수집·검수 결과와 원문 링크.

연구·교육 목적 프로젝트입니다. 사용 시 저장소 출처를 표기하고 원본 데이터 제공기관의 이용 조건을 확인해 주세요.
