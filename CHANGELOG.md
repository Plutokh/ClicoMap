# 변경 기록

## 미출시

- README를 프로젝트 소개, 실행, 데모, 기능, 모형·데이터 순으로 정리했습니다.
- 연구용 그래프와 PDF 표 추출 의존성을 실행 목록에 추가했습니다. 문서와 발표자료 제작 도구에서 사용자별 경로를 제거했습니다.
- 대용량 과거 재현 원장과 연구 검증 파일을 필요에 따라 복원할 수 있게 했습니다. 파일별 SHA-256과 기준 커밋은 [데이터 등록표](data/external_artifacts.json)에 기록합니다.
- 새 체크아웃에서 의존성 설치와 VOC 데모, 실제 정책 대조를 확인하는 GitHub Actions 검사를 추가했습니다. [모형 검증과 계산 재현](docs/MODEL_VERIFICATION.md)
- 주요 데이터의 판본·출처·이용 조건과 키 없는 AI 설정 예시를 추가했습니다. [데이터 준비](docs/DATA_MANAGEMENT.md) · [AI 연결](docs/GITHUB_HANDOFF.md#ai-연결)

## 2026-12-06 · PDF 기준 연도와 농도 변화량 지도

- PDF 분석 후 연도를 바꾸면 해당 연도의 사업 예산·대당 지원금·계획 대수를 적용합니다. 직접 수정한 값은 이어 쓰고 누락된 항목을 확인합니다.
- 서울 차량 2부제 사례에 적용·미적용 PM₂.₅ 모의의 차이를 한 장의 지도로 제공합니다. 날짜가 바뀌어도 색 범위를 유지합니다.
- 관련 자동 검사 106건과 실제 Groq 대화 5개 흐름·21턴을 확인했습니다. [변경사항과 검증 결과](https://github.com/Plutokh/ClicoMap/pull/26)

## 2026-11 · 대화·모형 구현과 공개자료 연결

- 입력 근거, 수치를 대입한 식과 결과를 현재 계산 기록에서 확인할 수 있습니다. [대화 입력과 검증 설계](docs/DIALOGUE_INPUT_ARCHITECTURE.md)
- 날씨 신호와 보관 농도 예측을 비교하고, 지역별·시기별 검증을 추가했습니다. [날씨 자료 검증](docs/WEATHER_FUSION_VALIDATION_2026-11-05.md) · [지역별 농도 검증](docs/REGIONAL_PM_VALIDATION_2026-11-05.md)
- 지원사업, 지역 난방, 산업·도로·항만의 공개 참고 입력을 추가했습니다. [입력 근거와 적용 범위](docs/POLICY_REFERENCE_INPUTS_2026-11-21.md)

## 2026-10 · 정책 검토와 과거 관측 비교

- 연차별 예산, 효과 지연과 월별 집행을 포함한 기간별 실행계획을 추가했습니다. [동적 시나리오와 계산 범위](docs/DYNAMIC_POLICY_PATHWAYS_2026-10-30.md)
- 다물질 배출 원장과 분야별 정책 사례를 연결했습니다. [통합평가](docs/INTEGRATED_POLICY_MODEL_2026-10-27.md) · [공개 대기·건강 사례](docs/REGIONAL_CHEMISTRY_HEALTH_2026-10-30.md)
- 검토 대상 지역의 과거 관측·공고와 보관 예측을 날짜 기준으로 비교합니다. [과거 관측 흐름](docs/QUESTION_HISTORY_2026-10-24.md) · [검증 기준](docs/MODEL_TRUST_REQUIREMENTS.md)

## 2026-09 · 지역 정책 비교와 검증 기반

- 기준안과 정책 대안을 비교하고, 입력 근거와 월별·일별 결과를 보고서에 보존할 수 있게 했습니다. [계획 모델 구조](docs/PLANNING_ARCHITECTURE.md)
- 자료 수집·가공과 과거 재현을 재실행할 수 있는 경로를 정리했습니다. [로컬 데이터 파이프라인](docs/LOCAL_PIPELINE.md)
