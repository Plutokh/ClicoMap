# 새 환경에서 실행하기

1. 저장소를 내려받고 [README의 실행 명령](../README.md#바로-시작하기)으로 앱을 엽니다.
2. 자연어 입력에 AI를 사용하려면 앱에서 공급자·모델과 본인 키를 설정합니다. 서버에서는 `CLICOMAP_ASSISTANT_BASE_URL`, `CLICOMAP_ASSISTANT_MODEL`과 공급자에 맞는 키 환경변수를 사용합니다. [연결 옵션](DEMO_AND_COMPATIBLE_LLM_2026-10-27.md)
3. 과거 모델 재현이나 공개자료 재수집이 필요하면 [데이터 준비](DATA_MANAGEMENT.md)에 따라 자료를 복원합니다.

## 의존성

| 파일 | 용도 |
| --- | --- |
| `clicomap/requirements.txt` | Streamlit 화면, PDF 첨부와 데이터 표시 |
| `requirements-policy.txt` | 앱과 정책 계산, 연구용 그래프·PDF 표 추출, 테스트 |
| `requirements-policy.lock.txt` | 정책 환경의 버전 고정 목록 |
| `requirements-weather.txt` | 기상 원자료 수집 |
| `requirements-policy-response.txt` | 공개 반응자료 수집 |

## 검증

필요한 데이터를 준비한 뒤 저장소 루트에서 `python -m pytest -q`를 실행합니다. 충남 반응곡선의 원자료 및 재현 절차도 별도 문서에서 확인할 수 있습니다. [충남 반응곡선 번들](POLICY_RESPONSE_SELF_CONTAINED_2026-09-13.md)

API 키, 로컬 Streamlit 연결 설정과 환경변수 파일은 각 실행 환경에서 관리합니다. 변경 버전과 검증 범위는 [변경 기록](../CHANGELOG.md)에 정리합니다.
