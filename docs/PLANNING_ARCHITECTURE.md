# 계획 계산의 모듈 경계

2026-09-19 기준. 제품 계산식과 저장 형식은 유지하고, 화면 밖에서도 계획을 검증·계산·보고할 수 있도록 책임을 나눴다.

| 위치 | 책임 | 주요 검증 |
| --- | --- | --- |
| `planning/contracts.py` | 요청·자료 묶음·계산 스냅샷의 타입 | `test_planning_service.py` |
| `planning/drafts.py`, `validation.py` | 기본값·기간 의미·입력 및 저장 결과 검증 | `test_app_policy.py`, `test_project_planning.py` |
| `planning/documents.py`, `migrations.py` | JSON v3/v4/v5, 해시, 이전 기록 보존 | `test_planning_service.py`, `test_project_planning.py` |
| `planning/service.py` | 검증 → 계산 경로 선택 → 스냅샷 생성 | `test_planning_service.py` |
| `planning/comparison.py` | 기존 엔진을 이용한 기준/A/B 비교·집계 | `test_app_policy.py`, `test_project_assessment.py` |
| `planning/state.py` | 대안 복사·문서 교체·초안 갱신 | `test_planning_service.py`, 화면 AppTest |
| `reporting/` | 계산 스냅샷에서 HTML·CSV 생성 | `test_planning_service.py` |
| `data_access/` | 명시적 자료 경로·읽기·버전·관측 집계 | `test_planning_data_access.py`, `test_dashboard_cache.py` |
| `dashboard/planning_*` | 위젯·세션 상태 반영·캐시·화면 구성 | `test_app_policy.py`, `test_project_planning.py` |
| `scenarios/`, `pipeline/` | 기존 정책 엔진·연구 계산 | 각 엔진 및 출처 검증 테스트 |

의존 흐름은 `dashboard → planning / reporting / data_access`, `reporting / data_access → planning`, `planning → scenarios / pipeline`이다. `planning`, `reporting`, `data_access`는 Streamlit과 dashboard를 import하지 않는다. `planning`은 파일 읽기·쓰기나 캐시를 관리하지 않는다.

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

`dashboard/plan_document.py`, `project_document.py`는 기존 import를 위한 연결부다. 신규 코드는 실제 책임 모듈을 직접 import한다. 이전 계산 API도 남겨 두었지만 신규 호출은 검증과 스냅샷을 함께 처리하는 `evaluate_plan()`을 사용한다.

JSON 키·버전·해시 방식과 기존 저장 기록의 입력 형태를 보존한다. 초안을 수정해도 이전 계산은 남고 stale로 표시한다. 대안 복사·문서 불러오기는 새 문서를 반환하며, 위젯 초기화 순서와 화면별 편집 상태 복원은 dashboard에서 담당한다. 전체 세션 저장소를 새로 설계하지 않았다.

HTML·CSV는 저장된 스냅샷만 사용한다. 장기·단기 시계열 CSV의 범위는 기존과 같은 선택 지역이며, 장기는 누적 열을 포함한다. 보고할 때 계산을 다시 실행하지 않는다.

## 실행할 검사

```powershell
.\.venv-policy\Scripts\python.exe -m pytest -q tests/test_planning_service.py tests/test_planning_data_access.py tests/test_import_contract.py
.\.venv-policy\Scripts\python.exe -m pytest -q tests/test_app_policy.py tests/test_project_planning.py tests/test_dashboard_cache.py
.\.venv-policy\Scripts\python.exe -m pytest -q
.\.venv-policy\Scripts\python.exe clicomap/smoke_test.py
```

리팩터링 전 기준 결과는 `tests/fixtures/planning_before_refactor.json`에 있으며 수치·저장 파일·HTML·CSV를 대조한다. 화면 공용 fixture와 헬퍼는 `tests/planning_support.py`, fixture 등록은 `tests/conftest.py`에 둔다. 테스트 모듈끼리 import하지 않는다.

2026-09-19 검증: 전체 pytest **290개 통과**, 기존 경고 27개, smoke **6개 통과**. 연구 소스 manifest의 현재 소스 38개와 보관 소스·기존 재생 기록의 해시가 유지되었다. 이번에는 연구 모델 재학습·재생을 다시 실행하지 않았다. 화면 동작은 Streamlit AppTest로 검증했으며 별도 브라우저 수동 검수는 수행하지 않았다.
