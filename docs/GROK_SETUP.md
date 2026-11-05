# Grok 연결과 답변 표시

이 문서는 Grok을 직접 선택할 때의 연결 예시입니다. 사용자가 Groq 키로 정정한 뒤의 기본 연결과 최신 설정은 [GROQ_SETUP.md](GROQ_SETUP.md)를 따릅니다.

2026-11-05

## 이 컴퓨터에서 한 번 설정

프로젝트의 `.streamlit/llm.local.json` 4번째 줄 `api_key`의 빈 따옴표 안에 본인의 xAI 키를 입력하고 저장합니다. 이 파일이 없다면 `.streamlit/llm.local.example.json`을 복사해 만듭니다.

```json
{
  "base_url": "https://api.x.ai/v1",
  "model": "grok-4.3",
  "api_key": "본인의 xAI 키",
  "protocol": "chat_completions"
}
```

화면을 새로고침하고 **설정 → AI 연결 설정 → 자동 연결 → 연결 확인**을 누릅니다. 키를 입력하기 전에는 AI 연결 없이 로컬 문장 해석을 사용합니다. 새 대화나 새 세션에서는 저장한 연결을 자동으로 읽습니다. 이미 열려 있던 세션에 직접 설정한 연결이 남았다면 자동 연결을 선택하세요.

`llm.local.json`은 Git에서 제외됩니다. 기존 `assistant.local.json`은 변경하지 않습니다. 새 프로필이 존재하면 키가 비어 있어도 이전 서버로 자동 복귀하지 않습니다. 저장된 연결 정보 삭제는 새 프로필을 빈 기본 설정으로 되돌립니다. 서버 환경변수를 명시적으로 설정한 경우에는 파일보다 우선합니다. `XAI_API_KEY`만으로도 Grok 기본 연결을 사용할 수 있으며, xAI 연결에 `OPENAI_API_KEY`를 대신 전달하지 않습니다.

현재 기본값은 기존 OpenAI 호환 Chat Completions 경로를 사용하며, `grok-4.3`에는 빠른 조건 추출을 위해 `reasoning_effort: none`을 보냅니다. 주소와 모델명은 설정에서 변경할 수 있습니다. [xAI 공식 전환 안내](https://docs.x.ai/developers/migration/may-15-retirement), [구조화 출력 안내](https://docs.x.ai/developers/model-capabilities/text/structured-outputs).

## 사용자에게 보이는 답변

- 질문한 결과와 확인한 조건을 먼저 보여줍니다.
- 예측·관측 기본 답변에서 모델명과 내부 비교 점수를 생략합니다. 모델·계산 방식에 관한 질문에는 원래의 방법 설명을 유지합니다.
- 가정과 해석상의 한계는 아래의 **주의사항**으로 분리합니다. 미확보 근거 때문에 결론을 낼 수 없다는 안내와 필수 재확인 질문은 본문에 남깁니다.
- 상세 모델 비교와 자료 출처는 결과의 별도 탭에서 확인합니다.
- 표시 방식만 바꿉니다. 저장된 수치, 검증용 원장, 보고서·JSON의 원래 계산 기록은 다시 작성하지 않습니다. LLM은 조건을 추출하며 숫자는 기존 계산·검증 경로에서 만듭니다.

실제 xAI 인증과 응답 속도는 사용자의 키를 넣은 뒤 확인해야 합니다. 자동 검사는 가상 키와 가상 응답만 사용합니다.
