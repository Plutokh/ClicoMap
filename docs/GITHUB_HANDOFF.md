# 새 환경에서 실행하기

1. 저장소를 내려받고 [README의 실행 명령](../README.md#바로-시작하기)으로 앱을 엽니다.
2. 자연어 입력에 AI를 사용하려면 앱에서 공급자·모델과 본인 키를 설정합니다. 기본 데모는 빈 설정에서 실행됩니다. [AI 연결](#ai-연결)
3. 과거 모델 재현이나 공개자료 재수집이 필요하면 [데이터 준비](DATA_MANAGEMENT.md)에 따라 자료를 복원합니다.

## 의존성

| 파일 | 용도 |
| --- | --- |
| `clicomap/requirements.txt` | Streamlit 화면, PDF 첨부와 데이터 표시 |
| `requirements-policy.txt` | 앱과 정책 계산, 연구용 그래프·PDF 표 추출, 테스트 |
| `requirements-policy.lock.txt` | 정책 환경의 버전 고정 목록 |
| `requirements-weather.txt` | 기상 원자료 수집 |
| `requirements-policy-response.txt` | 공개 반응자료 수집 |

## AI 연결

앱에서 **메뉴 → 설정과 연구 도구 → AI 연결 설정 → 직접 설정**을 열면 주소·모델·키를 입력하고 연결을 확인할 수 있습니다. 같은 컴퓨터에서 다시 사용할 때는 **이 컴퓨터에 연결 정보 저장**을 선택합니다.

서버에서 설정하는 경우 [빈 환경변수 예시](../.env.example)를 참고해 실행 환경에 사용할 공급자의 키 하나를 설정합니다. 공통 설정은 `CLICOMAP_ASSISTANT_*`를 사용합니다.

| 공급자 | 키 환경변수 | 서버 설정 |
| --- | --- | --- |
| Groq | `GROQ_API_KEY` | 키만 설정하면 앱의 기본 Groq 주소·모델을 사용합니다. |
| OpenAI | `OPENAI_API_KEY` | `CLICOMAP_ASSISTANT_MODEL`에 계정에서 사용할 모델 ID를 넣습니다. 주소 기본값은 공식 API입니다. |
| xAI | `XAI_API_KEY` | 키만 설정하면 앱의 기본 xAI 주소·모델을 사용합니다. |

PowerShell 7에서 Groq을 쓰는 예입니다.

```powershell
$env:GROQ_API_KEY = Read-Host 'Groq API key' -MaskInput
.\.venv-policy\Scripts\python.exe -m streamlit run clicomap/app.py
```

POSIX 셸에서는 예시를 `.env`로 복사해 사용할 값을 넣고 아래처럼 환경에 불러옵니다. 앱은 `.env` 파일을 자동으로 읽지 않습니다.

```bash
set -a
. ./.env
set +a
.venv-policy/bin/python -m streamlit run clicomap/app.py
```

API 키가 들어간 `.env`와 앱의 로컬 연결 파일은 각각 실행 환경에서 보관합니다. Git에는 값이 비어 있는 예시 파일을 포함합니다.

## 검증

새 체크아웃에서는 키나 대용량 자료를 준비하기 전에 기본 데모와 정책 재현 검사를 실행할 수 있습니다. [모형 검증과 재현](MODEL_VERIFICATION.md)

전체 검사는 필요한 자료를 복원한 뒤 저장소 루트에서 `python -m pytest -q`로 실행합니다. [충남 반응곡선 번들](POLICY_RESPONSE_SELF_CONTAINED_2026-09-13.md) · [변경 기록](../CHANGELOG.md)
