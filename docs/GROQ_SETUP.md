# Groq 연결

2026-11-05. Groq 키에는 `https://api.groq.com/openai/v1`을 사용합니다. Grok(xAI) 주소와 구분합니다. 기본 모델은 `openai/gpt-oss-120b`이며 설정에서 다른 호환 모델로 바꿀 수 있습니다.

`.streamlit/llm.local.json` 4번째 줄의 `api_key`에 키를 저장하면 앱이 자동으로 읽습니다. 공개 예시는 `.streamlit/llm.local.example.json`입니다. 실제 키 파일은 Git에서 제외됩니다. `GROQ_API_KEY` 환경변수도 지원하며 Groq 연결에 다른 제공자용 환경변수의 키를 대신 사용하지 않습니다.

기본 GPT-OSS 요청에는 구조화 JSON 스키마와 낮은 추론 수준을 사용합니다. 추론 내용은 응답에 포함하지 않으며 최대 출력은 4,096토큰으로 제한합니다. 앱 식별 헤더를 명시합니다. 응답을 받은 뒤에도 기존 형식·원문·단위 검증을 거쳐 조건만 채택하고, 계산과 결과 재현은 기존 계산 경로에서 수행합니다.

설정을 바꾼 뒤 화면을 새로고침하고 **설정 → AI 연결 설정 → 자동 연결 → 연결 확인**을 누르세요. 새 대화로 시작하면 이전 대화의 오류 안내와 구분해 확인할 수 있습니다.

공식 근거: [OpenAI 호환 연결](https://console.groq.com/docs/openai), [지원 모델](https://console.groq.com/docs/models), [구조화 출력](https://console.groq.com/docs/structured-outputs), [추론 설정](https://console.groq.com/docs/reasoning).
