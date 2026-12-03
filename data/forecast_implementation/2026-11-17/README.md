# 보관 PM2.5 중심 예측의 특성별 계산

`center-traces.parquet`는 `data/timestral_hybrid/2026-11-03`의 시군구·대상일 키마다 중심 예측 입력, 결측 채움값, 특성별 기여 및 집계값을 보관한다. `features.*`는 특성 변환 직후의 값, `filled_features.*`는 결측 행에 적용한 학습 중앙값, `contributions.*`는 표준화 특성에 Ridge 계수를 곱한 값이다. 지속성 모형에서는 전일 관측 하나가 중심값을 구성한다. Timestral 분위수는 원래 예측 원장에서 읽는다.

`ridge-parameters.json`에는 Ridge를 채택한 시군구별 특성의 학습 중앙값·평균·표준편차와 회귀계수, 벌점 α를 보관한다. 실제 사용값에서 학습 평균을 빼고 학습 척도로 나눈 뒤 회귀계수를 곱하면 그 특성의 중심값 기여를 재현할 수 있다.

`manifest.json`은 원래 예측 및 관측 자료, 지역별 중심 모형 선택, 계산 파일의 SHA-256을 기록한다. 생성 시 전 대상일의 중심값, 기여 합계 및 상한을 보관 원장과 대조한다. 마지막 대상일의 관측이 없으면 달력만 연장한다.

```powershell
.venv-policy/Scripts/python.exe -m scripts.research.build_forecast_implementation_traces --output data/forecast_implementation/2026-11-17
.venv-policy/Scripts/python.exe -m pytest -q tests/test_forecast_implementation.py
```

재생에는 원래 예측 원장에 연결된 관측·기상 입력과 보관 모델 선택 파일이 필요하다. 화면 표시에는 생성된 자료와 기존 공개 예측 원장만 필요하다.
