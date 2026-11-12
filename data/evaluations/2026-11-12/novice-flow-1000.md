# ClicoMap 사용자 질문 1,000개

기존 200개 질문과 후속 답변은 순서와 문장을 유지했습니다. 신규 질문 800개는 40개 분야에 걸친 200개 상황에서 만들었습니다. 각 상황은 대안·기준 설정, 조건 변경, 공개자료·검증, 결과 해석·설명 질문을 하나씩 포함합니다. 후속 질문 220개는 첫 질문 1,000개와 별도로 집계합니다.

신규 상황에 나오는 예산, 가동시간, 정책 일정은 검토용 입력입니다. 실제 시행이나 관측 여부는 각 질문이 요구하는 자료를 통해 따로 확인합니다. 기존 공표 사례에 대해서도 질문이 주장하는 내용과 확인된 기록을 구분합니다.

`novice-flow-scenarios.psv`의 각 행에는 지역, 상황 설명, 네 가지 질문, 첫 질문에 이어서 보낼 답변이 들어 있습니다. CSV에서는 같은 상황의 질문을 상황 번호로 묶어 볼 수 있습니다.

```powershell
.venv-policy/Scripts/python.exe scripts/research/build_novice_policy_questions.py --csv tmp/novice-1000/questions.csv
.venv-policy/Scripts/python.exe scripts/research/audit_novice_policy_flow.py tmp/novice-1000/audit --corpus data/evaluations/2026-11-12/novice-flow-1000.txt --expected-questions 1000
```

실행 기록에는 질문별 답변, 계산 경로, 적용 조건과 결과 유형이 포함됩니다. 실행 유형 집계와 실제로 질문에 맞는 답을 했는지는 각각 확인합니다. 계산·공개 기록으로 이어진 경우에도 요청한 정책과 지역, 기간, 근거가 일치하는지 별도로 검토합니다.

## 로컬과 Groq 실행 대조

1,000개 첫 질문과 220개 후속 입력을 원래 순서로 재생합니다. `novice-flow-original-intents.psv`는 기존 200개 첫 질문의 주목적을 기록하며 신규 질문은 상황 파일에 정의한 목적을 사용합니다. `novice-flow-review-notes.psv`에는 원문과 기준 버전 응답을 직접 대조한 항목의 기대 동작과 발견 사항을 남깁니다.

같은 로컬 검사가 끝난 다음 Groq 설정으로 재생하면 앱에서 실제 HTTP 요청을 보낸 경우, 앱 내부에서 처리한 경우와 오류로 대체한 경우가 각각 기록됩니다. 입력·응답 식별값과 HTTP 응답 상태, 해석 조건, 계산 결과 종류를 남깁니다. 응답 형식 통과는 해석 적합성이나 수치 정확도를 대신하지 않습니다.

```powershell
.venv-policy/Scripts/python.exe scripts/research/audit_novice_policy_groq.py tmp/novice-1000/live tmp/novice-1000/audit
.venv-policy/Scripts/python.exe scripts/research/index_novice_policy_review.py tmp/novice-1000/index tmp/novice-1000/baseline tmp/novice-1000/audit --groq tmp/novice-1000/live
```

두 번째 명령은 첫 질문과 후속 입력을 검증한 뒤 번호·분야·목적·기대 동작·실제 답변을 한 CSV로 만듭니다. `baseline`에는 수정 전의 같은 원문 실행 기록을 둡니다. 특정 경로를 수정한 뒤 같은 문항으로 다시 검증한 기록은 `--groq-rerun`으로 대조에 반영할 수 있습니다.
