# 화면·import·연구 공통 코드 정리

2026-09-18 · [1차 최적화](CODE_OPTIMIZATION_PLAN.md)에 이어 요청한 세 단계를 완료했다. 이번 단계는 책임 분리와 중복 제거이며, 실행시간 개선 수치를 새로 주장하지 않는다.

## 1. 화면 모듈 분리

`planning_workspace.py`는 **553줄에서 141줄**로 줄이고 화면 조립과 실행 순서를 맡겼다. 코드를 다른 파일로 옮긴 결과이므로 이 차이를 전체 코드 삭제량으로 계산하지 않는다.

| 모듈 (`clicomap/dashboard/`) | 책임 |
| --- | --- |
| `planning_workspace.py` | 지역·모드·계획 입력과 결과 화면 조립 |
| `planning_state.py` | 세션 초기화, 불러온 계획 적용, 기준/A/B 복사, 편집 초기화 |
| `planning_inputs.py` | 파일 불러오기, 연구 입력, 계획 목록, 배출 설정 |
| `planning_results.py` | 계산 실행 버튼, 이전 결과 안내, 비교·상세·다운로드 |
| `planning_data.py` | 자료 로딩, 관측 맥락, 파일 버전과 캐시 |
| `planning_calculation.py` | 기간 집계, 배출 비교 계산과 결과 캐시 |
| `policy_editor.py` | 정책 추가·수정·삭제와 입력 오류 표시 |
| `policy_map.py` | 결과 지도와 지역 선택 |

기존 `regional_policy.py`의 남은 기능을 위 모듈로 옮기고 파일을 제거했다. 화면 간 호출은 `render_editor`, `load_editor`, `render_error` 등 명시적인 함수로 연결한다. 위젯 키, 기준/A/B 복사, 편집 취소, 모드 전환, JSON v3/v4 변환과 마지막 계산 보존은 유지했다.

## 2. import 경로 통일

- 외부에서 프로젝트 코드를 가져올 때는 `clicomap.*`를 사용한다. 패키지 내부 상대 import는 같은 패키지 경로로 해석되므로 유지한다.
- `dashboard.*`, `pipeline.*`, `scenarios.*`, `mock.*`, `utils.*`를 별도 최상위 패키지로 불러오는 방식과 예외 처리로 경로를 바꾸는 fallback을 제거했다.
- `clicomap/__init__.py`를 추가했다. 직접 실행하는 앱·smoke·구축 도구는 필요할 때 **저장소 루트**를 경로에 넣는다. `clicomap` 디렉터리 자체를 경로에 넣지 않는다.
- 앱·테스트·벤치마크를 새 모듈로 연결했다. 다른 작업 디렉터리에서 앱을 읽어도 같은 클래스가 로딩되는지 별도 프로세스로 검사한다.

기존 저장 모델에 쓰인 `clicomap.pipeline.*` 클래스 경로는 유지했다. 실제 `improvement_v2`의 두 joblib 파일을 로딩했고, 연구 모델 재생도 기존 파일을 그대로 사용했다.

## 3. 연구 공통 코드

`clicomap/pipeline/research_common.py`에 반복된 기계적 처리를 모았다.

| 공통 처리 | 유지한 계약 |
| --- | --- |
| 연도별 학습·보정·평가 분할 | 학습 ≤ Y−2, 보정 Y−1, 평가 Y. 평가 결측 행과 원래 인덱스 보존 |
| 공개 시각을 고려한 보정 제한 | 기존 연속 보정 실험의 12월 30일 마감 및 다음 날 18시 공개 가정 유지 |
| CQR 잔차와 보정량 | 음수 보정 금지, 기존 유한 표본 분위수 사용 |
| 90/95% 구간 생성·포함 관계 | 음수 하한 방지, 95% 구간이 90% 구간 포함 |
| 개발 fold 지표 평균 | 기존 후보 선택 순서·조건 유지 |
| 새 실험의 공통 소스 기록 | 공통 함수와 분위수 구현의 실제 SHA256을 프로토콜에 추가 |

적용 대상은 `model_reliability`, `model_transport_replay`, `model_transport_intervals`, `continuous_anchor`, `continuous_anchor_blend`다. 실험별 특징 목록, 학습기, 선택 기준, 점수·보고 의미는 그대로 둔다. 독립 검수기의 보정량 재계산은 공통 함수를 사용하지 않아 독립성을 유지한다.

## 4. 기존 소스 해시 이관

연구 프로토콜은 실행 당시 소스의 해시를 저장한다. 따라서 리팩터링 후 현재 파일을 과거 파일과 같다고 취급할 수 없다.

`provenance.verify_fingerprint`는 원본 바이트가 같으면 `exact`, 명시적으로 이관한 소스는 `archived_source_with_verified_refactor`를 반환한다. 후자는 **원본 소스 사본, 현재 코드와 로컬 의존 파일 38개의 해시, 재생 증거 파일**을 모두 검증한다. 원본 코드 12개를 별도 기록했고, 데이터·모델·프로토콜의 바이트 불일치는 여전히 실패한다. 기존 `fingerprint` 함수는 실제 파일의 해시를 그대로 반환한다.

이관 규칙과 증거는 [출처 이관 기록](refactors/2026-09-18/README.md)에 있다. 기존 동결 프로토콜·예측·학습 파일은 수정하지 않았다.

## 5. 검증 결과와 재실행

- 전체 pytest **249개 통과**, 경고 27건. 1차 완료 시점 237개에서 import 계약 2개, 연구 공통 처리 3개, 출처 검증 7개를 추가했다.
- Streamlit AppTest로 기준/A/B, 편집·취소, 모드 전환, 저장·재열기, 관측 화면 흐름을 검사했다. smoke 검사 6개도 통과했다.
- 저장 모델의 **1,186,500개 변형별 행**에서 예측값·확률·90/95% 구간이 정확히 일치했다. 같은 지역·날짜의 여러 변형을 포함하므로 독립 관측 수가 아니다.
- 재생 범위는 선택된 blend의 2023/2024/2025, anchor 2종의 2025, reliability 6종의 2025, transport CQR 2종의 2025다. 다섯 연구 계열의 개발 단계 선택 결과도 저장 결과와 정확히 같았다.
- 여섯 연구 폴더의 루트 산출물 **188개**는 재생 전후 SHA256이 같았다. 동결 출처 검사도 통과했다.
- Python 164개 파일의 구문, 수정 문서의 로컬 링크 20개, `git diff --check`를 검사했다. 기존 연속 보정 검수 보고서의 출처도 원본 해시 또는 명시적 소스 이관으로 검증했다.
- 실제 브라우저 픽셀 비교·사용자 시험, 모델 재학습, 원자료 재수집, 2026년 독립 평가 목표값을 이용한 검증은 실행하지 않았다. 이번 결과는 리팩터링 동등성 확인이다.

저장소 루트에서 실행한다. 마지막 명령은 기존 로컬 연구 자료와 모델이 필요하며 계산에 시간이 걸린다. 읽기 전용 검수이며 검토 결과 JSON만 `tmp`에 저장한다.

```powershell
.\.venv-policy\Scripts\python.exe -m pytest -q
.\.venv-policy\Scripts\python.exe clicomap/smoke_test.py
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline --help
.\.venv-policy\Scripts\python.exe scripts/check_refactor.py --output tmp/refactor-replay.json
```
