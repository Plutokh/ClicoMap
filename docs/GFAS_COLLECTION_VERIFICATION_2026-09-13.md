# GFAS 전 기간 수집·검수

**2026-09-13 15:21 KST, 계획한 96개월 전체 수집·검수 완료.** 수집은 15:20 KST에 끝났고, 통합 자료·모델 입력·전 지구 원본 대조와 후속 검사까지 통과한 검수 작업이 종료 코드 0으로 정상 종료했다. `completion_status.json`의 `phase=complete`, 모델 입력의 `training_ready=true`를 확인했다. 이후 별도 작업에서 [GFAS 후보 비교 학습](GFAS_MODEL_COMPARISON_2026-09-13.md)도 완료했다. 아래는 수집·자료 검수 단계의 기록이다.

## 범위와 완료 판정

GFAS v1.2, UTC 배출일 **2018-01-01~2025-12-03**, 동아시아 경계 **서110·남25·동135·북45**, 0.1° 원격자다. 월별 요청 96개 중 마지막 요청은 2025년 12월 1~3일이다. PM2.5 배출 플럭스·상단 높이·최대 주입고도, 제공 시점 이후의 선택적 하단 높이를 수집한다.

다음 산출물과 검사를 모두 완료했다.

| 산출물 | 실제 완료 결과 |
|---|---|
| 월별 NetCDF·요청 이력 | **96개, 20,409,604 bytes**. 요청 ID·원본 해시·일별 UTC 시간·격자·변수/단위 검수 통과 |
| 시군구 UTC CSV | 250지역×2,894일 = **723,500행**, 중복/날짜 누락 없음 |
| 모델 입력 특징 | 기준 패널 **730,500행**, UTC D→KST D+2 연결. 원자료 범위 밖 7,000행은 NaN 및 source-present=0 |
| 별도 산술 검수 | 모든 지역·일 배출량을 별도 경계-격자 overlay로 재계산. 각 월의 광역 신호가 큰 지역·일 1건, 총 96건의 주변/광역/풍상 배출 재계산 |
| 원본 대조 | 2025년 3월 지역 추출과 기존 전 지구 원본의 같은 31일·네 변수 정확 일치 |
| 최종 입력 검사 | `model_gfas.require_ready()` 통과, 기존 v4 고정 파일 **15개** 해시 일치 |

모델 학습이나 정확도 비교는 이 수집·검수 작업에 포함되지 않는다. `model_updated=False`를 유지한다.

## 검수 결과와 저장 위치

수집된 배출 플럭스의 결측·음수·무한대는 모두 **0건**이며, 지역별 CSV의 배출 플럭스 결측도 0행이다. 모델 입력의 네 배출 특징에는 각각 **7,000행**의 결측만 존재한다. 해당 대상일은 2018-01-01~02의 500행과 2025-12-06~31의 6,500행으로, 원자료 범위 밖이며 source-present=0이다. 나머지 723,500행에는 추가 특징 결측이 없다.

| UTC 배출연도 | 요청 수 | 일수 | 지역·일 행수 |
|---|---:|---:|---:|
| 2018 | 12 | 365 | 91,250 |
| 2019 | 12 | 365 | 91,250 |
| 2020 | 12 | 366 | 91,500 |
| 2021 | 12 | 365 | 91,250 |
| 2022 | 12 | 365 | 91,250 |
| 2023 | 12 | 365 | 91,250 |
| 2024 | 12 | 366 | 91,500 |
| 2025 (12월 3일까지) | 12 | 337 | 84,250 |
| 합계 | **96** | **2,894** | **723,500** |

검수 증거와 산출물:

- [완료 상태](../clicomap/data/processed/gfas_v12/audit_v2/completion_status.json): 96개월 수집·검수 완료 및 최종 보고서 해시.
- [전체 검수 결과](../clicomap/data/processed/gfas_v12/audit_v2/audit_status.json): 날짜/지역 완전성, 전 행 독립 면적 재계산, 월별 공간 표본 96건, 모델 입력 연결 및 v4 보존 확인. 같은 폴더에 월별 증거 96개와 실행 환경 기록을 보존했다.
- [2025년 3월 전 지구 원본 대조](../clicomap/data/processed/gfas_v12/audit_v2/global_march_comparison.json): 31일·4개 변수 정확 일치.
- [시군구 통합 CSV](../clicomap/data/processed/gfas_v12/regional_v2/gfas_sgg_utc_2018-01-01_2025-12-03.csv): 723,500행, 46,128,071 bytes.
- [모델 입력 Parquet](../clicomap/data/processed/gfas_v12/features_v1/gfas_historic_lagged.parquet): 730,500행, 13,281,337 bytes.
- [특징 생성 상태](../clicomap/data/processed/gfas_v12/features_v1/build_status.json)와 [별도 입력 산술 검사](../clicomap/data/processed/gfas_v12/features_v1/independent_audit.json): `training_ready=true`.

추가한 회귀 검사를 포함한 **전체 자동 테스트 115개 통과**, 기존 경고 23개. 실자료 검사 `gfas_audit --require-complete`에 해당하는 전체 실행과 `check_gfas_features.py`, `check_gfas.py`도 통과했다. 수집·특징 코드와 패키지는 이번 검수 중 변경하지 않았다.

## 검수 구현

기존 `gfas_collect.py`, `gfas_features.py`의 수집·변환 정의와 이미 생성된 원본은 변경하지 않았다. 추가한 `clicomap/pipeline/gfas_audit.py`는 다운로드·인증·PM 정답 접근 없이 실제 자료를 재검사한다.

생산 코드의 `polygon_weights()`를 호출해 같은 결과만 재현하는 대신, GeoPandas 전체 레이어 overlay로 격자와 시군구의 교차면적을 다시 구한다. 모든 날짜에 `플럭스×교차면적×86400`을 계산해 CSV와 상대오차 1e-8 이내에서 비교한다. 주변·광역·풍상 예시는 격자 면적을 별도로 변환하고 스칼라 거리/방향과 합산으로 재계산한다. PM 정답을 보고 예시를 선택하지 않는다.

기간·지역 키, UTC 종료시각 D+1, 모델 대상일 D+2, 배출량/플럭스 결측 일치, 공간 커버리지 플래그, 원본/CSV/특징/코드 해시를 검사한다. 배출량 0은 보존하며, 결측을 0으로 바꾸지 않는다. 검수 월별 기록은 원본 및 검수 코드 해시가 같은 경우에만 재사용한다.

`scripts/finish_gfas_validation.py`는 실행 중인 수집을 확인하는 최대 6시간의 단발 로컬 작업이다. 여섯 달 이상 새로 모이면 특징/검수를 진행하고, 96개월 수집이 완료되면 전체 특징·통합 CSV·전 지구 원본 대조·기존 검사 두 개를 실행한다. 새 다운로드 요청을 제출하거나 수집 프로세스를 중복 실행하지 않는다. 수집이 멈추면 실패 상태를 기록하고 요청 이력을 확인하도록 중단한다.

검수 코드의 기간·윤일·결측·중복·단위 검사와 통합 CSV 부동소수점 재읽기 검사를 추가했다. 통합 CSV는 `float_precision='round_trip'`으로 읽어 저장된 실수를 정확히 복원한 뒤 월별 자료와 엄격하게 비교한다. 기본 CSV 파서의 재반올림을 파일 손상으로 오판하지 않도록 한 조치이며 비교 허용오차를 넓히지 않았다. 이전 검수 기록·코드 스냅샷은 `audit_v1`에 보존하고 최종 검수는 `audit_v2`에서 다시 실행한다.

## 원자료 품질상의 별도 주의점

공식 문서에 발표된 제한 관측·위성 중단·제품 변경 날짜를 [별도 JSON](GFAS_SOURCE_QUALITY_FLAGS_2026-09-13.json)에 기록했다. 파일과 배출량 값이 존재하더라도 해당 날짜의 위성 관측이 완전했다는 뜻은 아니다. 이 기록은 추가 진단을 위한 것이며 평가행을 제거하거나 값을 대체하지 않는다. [GFAS v1.2 공식 문서](https://confluence.ecmwf.int/spaces/CKB/pages/88247734/CAMS+global+biomass+burning+emissions+based+on+fire+radiative+power+GFAS+v1.2+data+documentation)

높이 기준의 문서/메타데이터 정합성과 실제 과거 게시 시각은 검증되지 않았다. 선택적 하단 높이 `apb`는 제공 시점 이전인 2018년 1~6월에는 요청하지 않았고, 요청한 2018년 7월에도 실제 응답에 없었다. 이후 요청 월에는 존재했다. 양의 배출에서 상단/최대 주입고도가 0인 격자·일은 각각 280,624건, 하단 높이가 0인 경우는 제공된 월에서 256,594건이다. 이 값들을 임의로 수정하지 않았으며, 높이는 모델 특징에 사용하지 않는다. 파일·산술 검수 통과는 실제 산불 배출량이나 연기 수송 정확도 검증이 아니다.

GFAS v1.2의 ADS 갱신은 2025-12-04부터 중단됐다. 후속 시간별 GFAS 1.4.2는 별도 ECMWF Data Portal 제품이며 이번 기간에 섞지 않는다. [ECMWF 변경 공지](https://forum.ecmwf.int/t/changes-to-cams-global-biomass-burning-emissions-based-on-fire-radiative-power-gfas-data-availability-on-ads-and-ecmwf-data-portal/14325)

## 현재 상태 확인·재실행

아래 경로는 저장소 루트 기준이다. 현재 수집과 검수 작업은 정상 종료됐다. 자료가 이미 완성되어 새 다운로드가 필요하지 않으며, 재검사가 필요한 경우 아래 명령을 사용한다.

```powershell
# 수집 상태
Get-Content clicomap/data/processed/gfas_v12/regional_v2/collection_progress.json
# 연결한 검수 작업 상태: phase=complete일 때 후속 대조까지 모두 통과
Get-Content clicomap/data/processed/gfas_v12/audit_v2/completion_status.json
# 전체 산술 검수 결과
Get-Content clicomap/data/processed/gfas_v12/audit_v2/audit_status.json

# 수집 완료 뒤 단독 재검사가 필요한 경우
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline.gfas_features --require-complete
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline.gfas_audit --require-complete
.\.venv-policy\Scripts\python.exe scripts/check_gfas_features.py
```

후속으로 [고정 GFAS 비교 절차](GFAS_MODEL_NEXT_STEP_2026-09-13.md)에 따른 v4·지역·공간 후보 비교 학습도 수행했다. [학습 결과](GFAS_MODEL_COMPARISON_2026-09-13.md)는 별도 기록이며 자료 검수 완료 상태와 구분한다.
