# GitHub 저장 범위와 새 환경 실행

2026-09-16 · 저장소: https://github.com/Plutokh/ClicoMap

코드, 테스트, 설정 예시, Implementation Plan, 검수 보고서, 노트북과 발표자료를 Git으로 관리한다. 기존에 추적하던 소규모 시군구 경계·CAPSS·활동변수·관측 Parquet도 유지한다. 비공개 저장소의 공개 범위는 변경하지 않는다.

## 로컬에 보존하는 자료

- `clicomap/data/raw/`, `airkorea/`, `CAPSS/`: 내려받은 원자료
- `clicomap/data/processed/`: 가공 패널, 검수 산출물, 충남 반응곡선 번들
- `clicomap/data/models/`: 학습된 모델
- `.venv-policy/`, `node_modules/`: 설치된 실행 의존성
- `tmp/`, API 인증정보와 `.env`, Streamlit secrets
- `.local-harness/`: 로컬 전용 하네스 설계·작업 명세·실행 기록 (2026-09-19 분리)

위 파일들은 GitHub 업로드에서 제외하며 로컬에서 삭제하지 않는다. 따라서 **Git clone만으로 현재 컴퓨터의 모든 관측·학습 결과가 복원되지는 않는다.** 기존 추적 Parquet은 최신 수집 전체를 대체하지 않는다. 이 저장소는 원자료·학습 모델의 전체 백업이 아니다.

## 실행

Python 3.12 이상에서 저장소 루트를 작업 폴더로 사용한다.

```powershell
python -m venv .venv-policy
.\.venv-policy\Scripts\python.exe -m pip install -r requirements-policy.txt
.\.venv-policy\Scripts\python.exe -m streamlit run clicomap/app.py
```

자료가 필요한 화면에서는 준비 안내가 표시될 수 있다. 충남 연구용 농도 비교에는 `clicomap/data/processed/lassocmaq_pilot_v2/response_bundle.json` 등이 별도로 필요하다. 원자료·학습 산출물은 사용 가능한 로컬 사본을 동일 상대 경로로 복원하거나 아래 수집·생성 절차로 재구성한다. 현재 화면의 경로·자료 검사를 기준으로 필요한 파일을 확인한다.

- [로컬 데이터 파이프라인](LOCAL_PIPELINE.md)
- [충남 반응곡선 수집·검수·생성](POLICY_RESPONSE_SELF_CONTAINED_2026-09-13.md)
- [예측 모델 학습·실행](CONTINUOUS_ANCHOR_2026-09-13.md)
- [화면 사용법](UI_GUIDE.md)

날씨 자료 수집에는 `requirements-weather.txt`, 공개 반응자료 수집에는 `requirements-policy-response.txt`의 추가 의존성이 필요하다. 인증정보는 실행 환경에서 별도로 설정하고 Git에 넣지 않는다. 외부 이메일·메시지·자료 요청을 보내지 않는 기존 방침을 유지한다.

```powershell
.\.venv-policy\Scripts\python.exe -m pytest -q
```

노트북과 보고서의 검증 결과는 작성 당시 자료에 대한 기록이다. GitHub 업로드 자체가 모델의 운영 승인이나 정책효과 검증을 뜻하지 않는다.
