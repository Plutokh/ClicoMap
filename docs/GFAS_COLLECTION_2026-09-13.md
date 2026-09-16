# GFAS 산불 자료 수집·변환 현황

2026-09-13 KST. 1차 수집은 사용자가 크롬에서 이용동의를 완료한 뒤 같은 로그인 세션으로 다운로드했다. 그때는 인증 토큰을 읽거나 저장하지 않았고 ERA5용 CDS 키도 전송하지 않았다. 이후 아래와 같이 사용자가 제공한 별도 ADS 설정으로 API 수집을 시작했다.

## 후속: ADS 인증·장기간 자동 수집 시작

**이후 복구/진행 갱신(13:10 KST):** 6개월 뒤 2018년 7월 응답의 `apb` 부재로 중단됐다. 필수 배출량 검사를 유지하면서 미제공 선택적 높이는 명시적으로 기록하도록 복구했다. 12개월 CSV 및 D+2 특징 91,250행 검수 완료, 장기 수집 계속 중. 새 변환/진행 폴더는 **`processed/gfas_v12/regional_v2/`**, 기존 `regional/`은 보존 기록이다. [원인·새 특징·재학습 전제](GFAS_MODEL_NEXT_STEP_2026-09-13.md).

- 수정된 사용자 홈 `.adsapirc.txt`의 ADS URL과 인증을 확인했다. 기존 GFAS 요청 조회 성공; 키는 ADS 인증에만 쓰고 로그/문서/저장소에 기록하지 않는다. ERA5 설정은 변경하지 않았다.
- 2025-03-26 동아시아 영역 API 시험 파일 **63,905 bytes**의 좌표 및 네 변수 값이 기존 전 지구 원본의 해당 영역과 일치했다. 기록: `raw/model_improvement_2026-09-12/gfas/regional/pilot_comparison.json`.
- **2018-01-01~2025-12-03, 96개월** 순차 자동 수집·검수·시군구 CSV 변환을 백그라운드로 시작했다. 첫 달 2018년 1월 원본 **146,878 bytes**, **7,750행** 변환 완료를 확인했다. 전체 완료를 의미하지 않으며 현재 상태는 아래 진행 JSON을 확인한다.
- 계획상 2,894 UTC일×250지역=**723,500행**이다. 2025년 12월은 1~3일만 포함한다. 최초 2일의 KST 입력용 2017년 말 선행 자료와 2025-12-04 이후 자료는 이번 기본 수집 범위 밖이다.
- 2018년 1~6월에는 제공되지 않는 `apb`(연기 하단 높이)를 요청하지 않는다. 7월부터 네 변수를 요청하지만 실제 응답에서 하단 높이가 없을 수 있음을 확인했다. 품질 JSON의 `requested_but_absent_variables`에 기록하고 0으로 채우지 않는다. 높이 기준 미확인 상태는 유지한다.
- 실행 코드: `clicomap/pipeline/gfas_collect.py`; 숨김 실행/재개: `scripts/start_gfas_collection.ps1`. 원본 및 요청 ID는 `raw/model_improvement_2026-09-12/gfas/regional/`, 현재 월별 CSV와 `collection_progress.json`은 `processed/gfas_v12/regional_v2/`에 저장한다.
- 전 기간 완료 후 `gfas_sgg_utc_2018-01-01_2025-12-03.csv`를 생성한다. **아직 기존 모델·UI·오차 수치에는 반영하지 않았다.**
- 기존 파일은 요청 내용·SHA256·코드·경계 해시가 일치할 때 재사용하고, 진행 중인 서버 요청은 ID로 재개한다. 불명확한 제출·불완전한 메타데이터는 중복 제출/덮어쓰기 대신 점검을 요청하며, 부분 전송은 같은 서버 결과로 다시 받는다. OS 파일 잠금은 프로세스 종료/재부팅 시 해제된다. 컴퓨터 종료 중 로컬 수집은 중단되며 부팅 후 아래 명령으로 재개한다.
- 첫 시험 중 발견한 완료 메타데이터 저장 및 Windows UTF-8 처리 문제를 수정하고, 관련 재사용 테스트를 추가했다. **전체 테스트 86개 통과**(기존 경고 22개). 시험 원본은 그대로 두고 복구 이력을 기록했다.

```powershell
# 저장소 루트: 실행 또는 재부팅 후 재개. 동시 중복 실행은 OS 잠금으로 거부한다.
.\scripts\start_gfas_collection.ps1
# 현재 진행 조회(네트워크/키 읽기 없음)
Get-Content .\clicomap\data\processed\gfas_v12\regional_v2\collection_progress.json
```

## 실제 완료

| 산출물 | 확인된 내용 |
|---|---|
| 하루 시험 | 2025-03-26, 전 지구 0.1°, 4개 변수, 727,396 bytes |
| 3월 전체 원본 | 2025-03-01~31, 전 지구 0.1°, 4개 변수, 18,961,726 bytes |
| 동아시아 추출 | 서110·남25·동135·북45, 200×250 격자×31일, 압축 NetCDF 192,527 bytes |
| 시군구 CSV | 고정 경계 250개×31일=7,750행, 500,409 bytes. UTC 일별 배출량이지 KST 일별 농도가 아님 |
| 원본 품질 | 4변수×31일 전 지구 검사에서 NaN·음수·무한대 0개. 미탐지 산불이 없다는 뜻은 아님 |
| 변환 품질 | 시군구 배출량 결측/중복 0개, 경계 전체 커버리지 확인; 시험일과 월 파일의 동일 날짜 동아시아 4변수 값 일치 |

원본: `clicomap/data/raw/model_improvement_2026-09-12/gfas/`.
산출물: `clicomap/data/processed/gfas_v12/`의 `gfas_2025-03-01_2025-03-31_sgg_utc.csv`, `gfas_2025-03-01_2025-03-31_east_asia.nc`, `gfas_2025-03-01_2025-03-31_quality.json`.

월 파일 SHA256: `4eb672f8be27046b5f7e4b128f429ee4cce418f5a1692f719974d02369164d5f`.
월 요청 ID: `58d6a519-04fd-4311-adcc-a55c20ada117`; 시험 ID: `52837b9f-c144-41fe-988e-d21c5fec91a3`.
정확한 전송시각은 기록하지 않아 `retrieved_at`은 null이며 검수시각을 별도로 기록했다. Downloads의 복사본도 삭제하지 않았다.

검증: 전체 테스트 **82개 통과**(기존 경고 22개). 별도 구현의 안동 3월 26일 교차면적 합산이 CSV 배출질량과 상대오차 1e-9 이내로 일치했다. 결과는 `independent_check.json`에 남겼으며, 이는 변환 산술 검증이지 실제 배출량/농도 정확도 검증이 아니다.

## 모델 투입 전 주의사항

- **시간:** [v1.2 문서](https://confluence.ecmwf.int/plugins/viewsource/viewpagesrc.action?pageId=514323238)처럼 NetCDF는 평균 구간 끝을 표시한다. 실제 `valid_time`은 3월 2일~4월 1일이며 UTC 배출일은 하루 전이다. 한국 일별 농도 날짜로 이름만 바꾸지 않았다.
- **미래정보 차단:** 배출일 D의 명목 제공시각은 다음 날 07 UTC다. KST 자정 입력으로는 빨라도 D+2이므로 CSV에 `earliest_kst_midnight_target_date`를 별도 저장했다. 실제 게시 지연까지 검증한 운영 가용성 보증이 아니다. 3월 26일 배출을 3월 26일 예보에 넣어 오차 감소를 주장하면 안 된다.
- **단위:** 농도(µg/m³)가 아닌 플럭스(kg/m²/s)다. EPSG:6933에서 시군구와 원격자 교차면적을 구하고 `Σ(플럭스×교차면적)×86400`으로 UTC 하루 배출질량을 계산했다. 수송·혼합·제거를 생략하고 이를 지표 농도로 바꾸지 않는다.
- **높이:** `apb`, `apt`, `mami` 원값을 보존했다. 구문서는 해수면 기준, 최신 파일의 top/bottom 설명은 지표 기준이므로 확인 전 ERA5 PBLH와 직접 연산하지 않는다. 동아시아에는 배출 양수·높이 0인 격자·일이 높이 변수마다 7,319개 있다. 이를 검증된 지표면 주입이나 실제 무산불로 단정하지 않는다.
- **검증:** 한 달은 사건 진단용이며 장기 학습/개발 기간 자료가 추가로 필요하다. 이미 본 2025·2026년 1~2월을 다시 새 독립시험으로 사용하지 않는다. 이번에는 v4 모델·점수·UI를 바꾸지 않았다.

## 다음 단계와 사용자 준비

1. ADS 설정 저장·인증 시험 완료. 새 환경에서는 [ADS API 안내](https://ads.atmosphere.copernicus.eu/how-to-api)의 `url:`·`key:`를 `C:\Users\ekh29\.adsapirc.txt`에 저장한다. 기존 ERA5용 `.cdsapirc.txt`는 유지한다.
2. 지역 추출 대조를 통과해 장기 수집을 시작했다. 진행 JSON의 전 기간 완료와 통합 CSV 품질을 확인한 뒤 새 모델 실험으로 이동한다.
3. [ADS v1.2](https://ads.atmosphere.copernicus.eu/datasets/cams-global-fire-emissions-gfas)는 **2025-12-03까지**다. 이후 v1.4.2는 [공식 이전 안내](https://forum.ecmwf.int/t/changes-to-cams-global-biomass-burning-emissions-based-on-fire-radiative-power-gfas-data-availability-on-ads-and-ecmwf-data-portal/14325)에 따라 ECMWF Data Portal 권한이 추가로 필요하다. 이번 동의만으로 이 권한도 있다고 가정하지 않는다.
4. 버전 간 위성/시간집계 차이, 상층풍·수송, 높이 기준과 게시 지연을 확인한다. 과거 자료만 사용하는 예측 특징과 사건 사후분석을 분리한다.
5. 고정 개발연도·새 실험 폴더에서 개선 효과를 비교한다. 수집 자체를 오차 감소나 정책효과 검증으로 보고하지 않는다.

## 재현

```powershell
# 이미 생성한 결과를 덮어쓰지 않는다. 새 환경에서 원본을 배치한 뒤 실행한다.
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline.gfas --input clicomap/data/raw/model_improvement_2026-09-12/gfas/gfas_v12_2025-03_global.nc --start 2025-03-01 --end 2025-03-31 --request-id 58d6a519-04fd-4311-adcc-a55c20ada117
.\.venv-policy\Scripts\python.exe scripts/check_gfas.py
.\.venv-policy\Scripts\python.exe -m pytest tests/test_gfas.py -q
```

Contains modified Copernicus Atmosphere Monitoring Service Information 2025. Neither the European Commission nor ECMWF is responsible for its use.
