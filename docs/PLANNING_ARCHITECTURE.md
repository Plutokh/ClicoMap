# 계획 계산의 모듈 경계

2026-10-13 기준. 기존 계산식과 호환 형식을 유지하며, 화면 밖에서도 계획을 검증·계산·이관·보고할 수 있도록 책임을 나눴다.

| 위치 | 책임 | 주요 검증 |
| --- | --- | --- |
| `planning/contracts.py` | 요청·자료 묶음·계산 스냅샷의 타입 | `test_planning_service.py` |
| `planning/drafts.py`, `validation.py` | 기본값·기간 의미·입력 및 저장 결과 검증 | `test_app_policy.py`, `test_project_planning.py` |
| `planning/documents.py`, `migrations.py` | JSON v3/v4/v5, 해시, 이전 기록 보존 | `test_planning_service.py`, `test_project_planning.py` |
| `planning/project_migration.py` | 목적별 이관 가능성·입력 검증, 원문 보존 | `test_project_migration.py`, `test_migration_archive.py` |
| `planning/daily_export.py` | 같은 자료로 연도별 원장 생성·요약 대조·원자적 CSV 쓰기 | `test_daily_export_acceptance.py` |
| `planning/service.py` | 검증 → 계산 경로 선택 → 스냅샷 생성 | `test_planning_service.py` |
| `planning/comparison.py` | 기존 엔진을 이용한 기준/A/B 비교·집계 | `test_app_policy.py`, `test_project_assessment.py` |
| `planning/state.py` | 대안 복사·문서 교체·초안 갱신 | `test_planning_service.py`, 화면 AppTest |
| `reporting/` | 계산 스냅샷에서 HTML·CSV 생성 | `test_planning_service.py` |
| `reporting/detailed_report.py`, `daily_download.py` | 상세 HTML, 일별 CSV·계산 조건 ZIP 묶기 | `test_detailed_report.py`, `test_daily_export_acceptance.py` |
| `dashboard/planning_exports.py` | 명시적 생성, 세션별 결과 보관·이전 결과 무효화 | `test_p4_journeys.py` |
| `data_access/` | 명시적 자료 경로·읽기·버전·관측 집계 | `test_planning_data_access.py`, `test_dashboard_cache.py` |
| `dashboard/planning_*` | 위젯·세션 상태 반영·캐시·화면 구성 | `test_app_policy.py`, `test_project_planning.py` |
| `scenarios/`, `pipeline/` | 기존 정책 엔진·연구 계산 | 각 엔진 및 출처 검증 테스트 |

의존 흐름은 `dashboard → planning / reporting / data_access`, `reporting / data_access → planning`, `planning → scenarios / pipeline`이다. `planning`, `reporting`, `data_access`는 Streamlit과 dashboard를 import하지 않는다. 일반 계획 서비스는 자료 로딩·파일 쓰기·캐시를 관리하지 않는다. `daily_export`만 호출자가 지정한 출력 파일에 검증된 원장을 쓴다.

## 도로이동 NOx A/B 선택 분석

`planning/road_comparison.py`는 한 시군구·단기·NOx·차량 운행제한 A/B 각각 1개에 한정한
입력 검증, 전체 연도 활동량 정규화, 준수율 민감도와 동률 전환점을 담당한다.
`comparison.py`와 `daily_export.py`는 선택 필드가 있을 때 도로이동 재고만 기존 질량 엔진에 전달한다.
다른 부문의 재고가 일별 가중치에 섞이지 않으며 기존 일반 계획 경로는 유지한다.

선택적인 v5 입력 `road_comparison`과 결과 `road_analysis`/`road_analysis_hash`를 저장한다.
기준 민감도 행은 실제 계산 요약과 대조하고 저장 재열기에는 해시·입력 범위·분석 수식을 검증한다.
`dashboard/road_comparison.py`가 입력과 그래프, `reporting/road_comparison.py`가 저장 결과의
HTML/SVG와 민감도 CSV를 제공한다. 일별 ZIP에도 분석 기록을 포함한다.
검사는 `test_road_comparison.py`, `test_road_comparison_ui.py`를 사용한다.

`planning/candidate_explorer.py`는 단기 NOx의 제한일수·준수율 격자를 순수 함수로 탐색한다.
선택적인 v5 입력 `candidate_explorer`를 검증·저장하고, 전체 후보 기록은 별도 JSON/CSV로 내보낸다.
적용 전 자료/조건 해시 대조와 전체 재계산을 수행하며 A/B 정책·도로 준수율·판단 조건을 함께 교체한다.
후보 비용 메타데이터는 외부 물리모형 요청 해시에 영향을 주지 않는다.
`dashboard/candidate_explorer.py`가 입력·산점도·선택·이전 기록 무효화를 담당하고
`planning_state.set_from_draft`가 가져오기·모드 전환·적용 때 후보 위젯도 복원한다.
검사는 `test_candidate_explorer.py`, `test_candidate_explorer_ui.py`다.
범위와 비용 식은 [후보 탐색 안내](ROAD_CANDIDATE_EXPLORER.md)를 따른다.

## 화면 없는 호출

```python
from pathlib import Path
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.planning_inputs import load_planning_inputs
from clicomap.planning.drafts import new_draft
from clicomap.planning.documents import dumps
from clicomap.planning.service import evaluate_plan
from clicomap.reporting.project_export import regional_results_csv

paths = DataPaths(Path('clicomap/data'), Path('tmp/planning/example'))
inputs = load_planning_inputs(paths, workflow='emissions')
request = new_draft('emissions', inputs.codes[0], project_kind='short_term')
# 실제 근거에 따라 request['plans']['A']와 기간·기준연도를 설정한다.
calculation = evaluate_plan(request, inputs)

# 읽기·계산은 파일을 만들지 않는다. 저장은 호출자가 명시한다.
output = paths.output_path('snapshot.json')
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(dumps(calculation), encoding='utf-8')
paths.output_path('regions.csv').write_bytes(regional_results_csv(calculation, {}))
```

메모리 자료를 사용하는 호출자는 `PlanningInputs(codes, versions, capss, edges, weather, curve)`를 직접 구성할 수 있다. 자료는 호출 중 변경하지 않는다. 서비스는 `PlanningRequest`를 검증하고 복사하며, 반환 스냅샷의 입력·버전·결과도 복사한다. 타입은 설명용이며 런타임 검증을 대신하지 않는다.

## 자료와 캐시

- `DataPaths`의 입력은 `static/sgg.geojson`, `processed/`를 포함하는 자료 루트다. 출력 루트는 입력 루트 밖에 둔다. `output_path()`는 출력 루트 밖이나 입력 안으로 벗어나는 경로를 거부한다.
- 계획 화면은 호출 시점의 `CLICOMAP_DATA_ROOT`, `CLICOMAP_OUTPUT_ROOT`를 읽는다. 기본값은 저장소의 `clicomap/data`, `tmp/planning`이다. 별도 실행은 서로 다른 출력 하위 폴더를 지정한다.
- 이 설정의 범위는 **계획 기능**이다. 기존 관측/예시 화면과 연구 파이프라인의 전역 경로·CLI·저장 모델 클래스는 변경하지 않았다.
- 자료 로더는 읽는 동안 파일이 바뀌면 오류를 반환한다. 누락된 관측은 빈 현황이며, 부족한 계산 자료는 계산 전에 오류로 처리한다. 모의 자료를 생성하거나 입력 파일을 고치지 않는다.
- UI 캐시는 절대 파일 경로·크기·수정 시각과 요청·버전·지역 목록을 사용한다. 계산만 캐시하고 검증·계산 시각·스냅샷 생성은 매번 수행한다. 파일 식별자가 없는 메모리 호출은 UI 캐시를 공유하지 않는다.
- 파일 크기·수정 시각은 빠른 캐시 식별자다. 같은 경로의 파일 내용을 바꾸면서 두 메타데이터까지 그대로 보존한 경우는 탐지하지 못한다. 연구 출처용 SHA-256과 별개다.

## 호환과 상태

호출자가 없어진 `dashboard/plan_document.py`, `project_document.py`와 계산 캐시의 옛 별칭 API는 제거했다. 문서·보고 호출은 `planning.documents`, `reporting`을 직접 사용하며 계산 진입점은 검증과 스냅샷을 함께 처리하는 `evaluate_plan()`이다. JSON v3/v4/v5 읽기와 이관 원문 보존은 그대로 유지한다.

`dashboard/planning_analysis.py`는 분석 선택과 같은 세션의 설정 복원을, `planning_downloads.py`는 계산 스냅샷 다운로드를 조립한다. 비활성 분석 설정은 세션에만 보관하며 다른 문서 불러오기 시 복원하지 않는다. `history_replay.py`의 단일 대화창은 관측·기상과 `policy_history_pip.render_events()`의 실제 공고 탐색을 함께 제공한다.

JSON 키·버전·해시 방식과 기존 저장 기록의 입력 형태를 보존한다. 초안을 수정해도 이전 계산은 남고 stale로 표시한다. 대안 복사·문서 불러오기는 새 문서를 반환하며, 위젯 초기화 순서와 화면별 편집 상태 복원은 dashboard에서 담당한다. 전체 세션 저장소를 새로 설계하지 않았다.

기존 HTML·CSV와 새 상세 HTML은 저장된 스냅샷만 사용하며 재계산하지 않는다. 선택 지역 시계열 CSV의 범위는 유지하고 장기는 누적 열을 포함한다. 새 전체 지역 일별 CSV는 별도 명시적 요청으로, 스냅샷과 동일한 입력·자료 버전으로 연도별 재계산한다. 지역·일자·계획 유일성 및 요약 수치가 모두 맞아야 임시 파일을 최종 파일로 교체한다. 자료 변경·오류 시 부분 결과를 게시하지 않는다. ZIP 준비는 작업별 임시 폴더를 사용하고 정리하며, 세션에는 압축 파일만 보관한다.

단기 계산 스냅샷에는 선택적으로 `decision_evidence`와 `decision_evidence_hash`를 저장한다. `planning/decision_evidence.py`가 관측·예보의 허용 필드, 지역·기간, 시간대·지연 상태, 등급·날짜별 제공 여부를 검증한다. UI는 계산 버튼을 누른 순간의 지역별 조회 결과만 전달하며 서비스와 보고서는 API를 호출하지 않는다. 근거는 물리 계산 입력·캐시 키와 분리되어 자동 갱신이 기존 결과를 무효화하지 않는다. 새 계산 시점에만 새 근거로 교체한다. JSON 파서는 계산 입력과의 범위 일치 및 근거 해시를 검사하며, 근거가 없는 기존 v3/v4/v5 기록도 유지한다. 해시는 실수로 바뀐 기록을 탐지하기 위한 것이며 출처의 전자서명은 아니다.

목적별 이관은 `preview_migration()`과 `migrate_project()`를 사용한다. 새 v5 문서의 선택적 `migration_source`에 원문 base64·SHA-256·원본 버전을 담으며 새 계산은 비운다. `document_for_save()`로 저장해야 편집·재계산 뒤에도 원문이 유지된다. 기존 파서·요약 보고서와 회귀 fixture는 유지한다.

## 대화에서 기간이나 여러 조건을 바꿀 때

후속 질문이 기존 분석의 조건을 바꾸는 요청이면, 대상 분석과 수정할 항목부터 확인합니다. 이번 문장의 값과 단위가 분명한 항목만 바꾸고, 나머지는 이전에 확인한 값을 이어갑니다. 기존 값과 새 값이 충돌하거나 모형의 필수 입력이 비어 있으면 필요한 항목만 질문합니다. 한 요청에 묶인 값은 모두 확인한 뒤 적용하고, 확인 중에는 직전 결과를 보존합니다. 새 지역이나 정책을 지정하면 이전 현장의 입력을 이어 쓸 수 있는 범위부터 확인합니다.

`assistant/policy_dates.py`는 시작·종료의 역할, 월·일 정밀도, 같은 해·다음 해 표현, 원문 위치를 함께 읽습니다. 월·일을 숫자 하나로 합치거나 시행일에 관측 날짜를 넣기 전에 역할을 확인합니다. 기간을 변경할 때는 활성 분석의 대상과 단위를 먼저 확인하며, `시작은 11월, 끝은 다음 해 2월`의 두 경계를 같은 변경으로 처리합니다.

- 성수기 전력은 반복되는 월 구간만 적용합니다. 사용자가 특정 일자를 쓰면 그 경계의 월만 다시 확인합니다.
- 날짜별 시행일수는 시작일과 종료일의 일자가 필요합니다. 이전 계산을 보존하고, 사용자가 이미 준 월과 요일을 유지한 상태에서 모자란 일자만 차례로 확인합니다.
- 진행 중인 차량 운행제한 분석에서는 종료일의 상대 연도를 변경된 시작일에 맞춥니다. 날짜, 제외일, 시행일당 운영비를 함께 바꾸는 요청은 필요한 항목을 확인한 뒤 적용합니다. 결과 기록에는 연도별 시행일 배분과 시행일당 비용을 대입한 식을 표시합니다.
- 보관 예보의 대응 일정에서는 평가 시작·종료, 조치별 운영 요일, 공통 발령 농도를 따로 읽습니다. 종료일만 잘못된 경우 날짜 하나를 다시 받거나 기간 전체를 새로 지정할 수 있습니다. 별도의 정책 평가 요청에는 보류 중인 예보 조건을 전달하지 않습니다. 계산 기록에는 보관 관측을 바탕으로 센 고농도일 대응과 시나리오 시행 비용을 대입한 식을 표시합니다.
- 달력 기준 보일러 효과는 시작 연도가 확정되어 있으면 그해 11월 1일부터 다음 해 2월 말일까지 평가합니다. 확정 연도가 없으면 연도만 묻고 같은 변경에 포함된 값을 함께 적용합니다.

LLM에는 원문과 연결된 입력 후보를 보냅니다. 유효한 입력은 계산기에 전달하고, 일수·전력량·감축량·비용은 각 모형에서 구합니다. 현재 계산 기록에서는 실제 적용값, 해당 값이 들어간 식, 분석 수치를 대조할 수 있습니다.

## 실행할 검사

```powershell
.\.venv-policy\Scripts\python.exe -m pytest -q tests/test_planning_service.py tests/test_planning_data_access.py tests/test_import_contract.py
.\.venv-policy\Scripts\python.exe -m pytest -q tests/test_app_policy.py tests/test_project_planning.py tests/test_dashboard_cache.py
.\.venv-policy\Scripts\python.exe -m pytest -q
.\.venv-policy\Scripts\python.exe clicomap/smoke_test.py
```

리팩터링 전 기준 결과는 `tests/fixtures/planning_before_refactor.json`에 있으며 수치·저장 파일·HTML·CSV를 대조한다. 화면 공용 fixture와 헬퍼는 `tests/planning_support.py`, fixture 등록은 `tests/conftest.py`에 둔다. 테스트 모듈끼리 import하지 않는다.

2026-09-19 검증: 전체 pytest **290개 통과**, 기존 경고 27개, smoke **6개 통과**. 연구 소스 manifest의 현재 소스 38개와 보관 소스·기존 재생 기록의 해시가 유지되었다. 이번에는 연구 모델 재학습·재생을 다시 실행하지 않았다. 화면 동작은 Streamlit AppTest로 검증했으며 별도 브라우저 수동 검수는 수행하지 않았다.

2026-09-20 P4 검증: 전체 pytest **355개 통과**, 기존 경고 27개, smoke **6개 통과**. 이관·재저장·재열기, 일별 합계·결측·자료 변경·원자적 실패, 4개 모드 상세 보고, 화면 상태를 검사했다. 최대 범위 및 실제 브라우저 검수의 세부 범위·제한은 [P4 검증 기록](P4_IMPLEMENTATION_2026-09-20.md)을 따른다.
