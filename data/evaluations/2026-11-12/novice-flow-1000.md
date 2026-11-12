# ClicoMap 사용자 질문 1,000개

기존 200개 질문과 후속 답변은 순서와 문장을 유지했습니다. 신규 질문 800개는 40개 분야에 걸친 200개 상황에서 만들었습니다. 각 상황은 대안·기준 설정, 조건 변경, 공개자료·검증, 결과 해석·설명 질문을 하나씩 포함합니다. 후속 질문 220개는 첫 질문 1,000개와 별도로 집계합니다.

신규 상황에 나오는 예산, 가동시간, 정책 일정은 검토용 입력입니다. 실제 시행이나 관측 여부는 각 질문이 요구하는 자료를 통해 따로 확인합니다. 기존 공표 사례에 대해서도 질문이 주장하는 내용과 확인된 기록을 구분합니다.

`novice-flow-scenarios.psv`의 각 행에는 지역, 상황 설명, 네 가지 질문, 첫 질문에 이어서 보낼 답변이 들어 있습니다. CSV에서는 같은 상황의 질문을 상황 번호로 묶어 볼 수 있습니다.

```powershell
.venv-policy/Scripts/python.exe scripts/research/build_novice_policy_questions.py --csv tmp/novice-1000/questions.csv
.venv-policy/Scripts/python.exe scripts/research/audit_novice_policy_flow.py tmp/novice-1000/audit --corpus data/evaluations/2026-11-12/novice-flow-1000.txt --expected-questions 1000
```

실행 기록에는 질문별 답변, 계산 경로, 적용 조건과 결과 유형이 포함됩니다. 실행 유형 집계와 실제로 질문에 맞는 답을 했는지는 각각 확인합니다. 계산·공개 기록으로 이어진 경우에도 요청한 정책과 지역, 기간, 근거가 일치하는지 별도로 검토합니다.
