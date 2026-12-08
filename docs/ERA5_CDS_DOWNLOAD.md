# ERA5 CDS 직접 다운로드

## 현재 상태 (2026-09-12)

- **전체 완료:** 2018~2025 96개월+시작일 보완 수집과 월별/통합 CSV 변환이 2026-09-11 18:58 KST에 끝났다. 통합 CSV 730,500행(약 289MB), 중복·기상 결측 0, 전 행 24시간 유효.
- **후속 처리 완료:** 09-12 표준 기상 적재·PM 결합·기준선 OLS 학습과 시간/지역 검증을 실행했다. [결과와 오차 보완 계획](ERA5_BASELINE_RESULTS_2026-09-12.md). 전체 수집을 다시 실행할 필요는 없다.
- 기상 자료의 완결성과 예측 정확도·정책효과 검증은 별개다. OLS 음수/고농도 오차가 남아 서비스 승인은 보류했다.

### 수집 시작 당시 기록 (2026-09-10)

- **2024년 1월 완료:** 250개 고정 시군구 × 31일 = 7,750행, 전 행 24시간 유효. CSV와 품질 보고서 생성·검증 완료.
- **2018년 1월도 완료:** 전체 수집의 첫 월을 실제 내려받아 같은 기준으로 별도 변환 검증했다. 7,750행 전부 유효하며 월초 보완도 포함됐다.
- 첫날 보완 요청 ID: `395220a8-4462-49fb-9ac4-ab46540c002e`. UTC 2023-12-31 16:00~23:00의 8시간을 별도 수집했다.
- **2018~2025년 전체 수집 시작:** 당시 96개월 + 2017-12-31 UTC 16~23시 보완을 요청했다. 완료 여부는 수집 상태 JSON과 최종 품질 보고서로 판단하며, 현재는 두 보고서 모두 완료 상태다.
- 첫 보완/월별 요청 ID: `f1e2d9d9-7b89-4dc9-8e39-ba3a059afd44`, `cecd1cdd-f2cc-40c5-a544-58d28eb0d733`.
- 사용자 최종 확인에 따라 한 달 제한이 아니라 전체 기간을 수집한다. 시험 원본을 단순 외삽한 전체 ZIP 예상량은 약 1GB 내외이며, 월별/통합 CSV와 처리 중 임시 파일 용량은 별도다. 확정 용량이나 처리시간 보장은 아니다.
- CDS API 인증은 사용자 로컬 설정에서 읽는다. 토큰이나 개인 인증 파일은 저장소·로그에 넣지 않는다.

## 최초 시험 요청

- 데이터셋: [ERA5 hourly data on single levels](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels?tab=download)
- 요청 ID: `80048c3f-97b2-49c0-ad8d-e2c746eb4e16`
- 제출: 2026-09-10, 화면 표시 14:26:15
- 서버 결과: Successful, 2026-09-10 화면 표시 14:31:06 완료, 처리 시간 4분 51초, 표시 크기 9.12 MB.
- 당시 로컬 상태: 다운로드·원본 검수·시군구/KST 일별 CSV 변환 완료. 이 최초 시험 시점에는 전체 기간 수집과 실자료 학습을 아직 수행하지 않았다.
- 사용자 계정 로그인과 데이터셋 라이선스 동의 후 웹 폼으로 제출했다.

| 항목 | 선택 |
|---|---|
| Product type | Reanalysis |
| Year / Month / Day | 2024 / January / 01~31 |
| Time | 00:00~23:00 전체, UTC |
| Area | North 39, West 124, South 32, East 132 |
| Data format / Download format | NetCDF4 (Experimental) / Zip |

선택 변수 7개:

```text
10m_u_component_of_wind
10m_v_component_of_wind
2m_dewpoint_temperature
2m_temperature
surface_pressure
total_precipitation
boundary_layer_height
```

요청 후 [Your requests](https://cds.climate.copernicus.eu/requests?tab=all)에서 처리 상태와 다운로드를 확인한다. Accepted/Running은 접수/처리 중이며 다운로드 완료가 아니다. 실패 시 같은 요청을 반복 제출하기 전에 오류 내용을 확인한다.

## 원본과 후처리의 구분

원본 보관 위치: `clicomap/data/raw/weather/cds/era5_single_levels_2024_01_utc.zip`. 대용량 원본이 저장소에 올라가지 않도록 해당 폴더는 Git에서 제외한다. API 토큰·계정 비밀번호는 이 문서나 원본 메타데이터에 저장하지 않는다.

검수 도구: `scripts/inspect_era5_cds.py`. ZIP CRC, SHA-256, NetCDF 변수·차원·시간·결측·값 범위를 읽기 전용으로 확인한다. 선택 의존성은 `requirements-weather.txt`에 기록했다. 원본을 풀거나 바꾸지 않고 검사하며 `training_ready=False`를 유지한다.

### 2026-09-10 원본 검수 결과

- 파일 크기: 9,116,333 bytes. ZIP CRC 검사 통과.
- SHA-256: `438819a116f643f685d2c0fd5dc2df2b8a42745638dec575fcc8123d5ad82f20`
- ZIP 내부 NetCDF 2개: `data_stream-oper_stepType-instant.nc`(6개 변수), `data_stream-oper_stepType-accum.nc`(강수).
- 두 파일 모두 UTC 2024-01-01 00:00~2024-01-31 23:00, 중복 없는 744개 시각, 간격 3,600초.
- 위도 29개(32~39°N), 경도 33개(124~132°E), 957격자. 모든 기상 변수의 크기 `744 × 29 × 33`.
- `u10`, `v10`, `d2m`, `t2m`, `sp`, `blh`, `tp`의 결측/비유한 값 각각 0개.
- 단위 확인: U/V `m s**-1`, 기온/이슬점 `K`, 지표기압 `Pa`, PBLH/강수 `m`.
- 관측 정확도나 정책효과 성능을 검증한 것은 아니다. 전날 UTC 보완과 시군구/KST 변환 전에는 학습용 자료로 표시하지 않는다.
- 상세 결과는 원본 옆 `era5_single_levels_2024_01_utc.inspection.json`에 저장했다. 다운로드 폴더의 원래 ZIP도 삭제하지 않고 남겼다.

검수 재실행:

```powershell
.\.venv-policy\Scripts\python.exe -m pip install -r requirements-weather.txt
.\.venv-policy\Scripts\python.exe -u -X utf8 scripts/inspect_era5_cds.py clicomap/data/raw/weather/cds/era5_single_levels_2024_01_utc.zip
```

CDS 원본은 시간별 격자 NetCDF이고, 기존 `pipeline weather` 명령이 받는 시군구 일별 CSV와 다르다. 원본을 바로 해당 명령에 전달하지 않는다. 새 `clicomap.pipeline.era5_cds` 모듈이 검수와 일별 CSV 변환을 수행한다.

- 기존 프로젝트 달력: KST 01:00~다음 날 00:00 표본을 그 날짜에 집계한다.
- 2024년 1월 1일의 완전한 집계에는 2023-12-31 UTC 16:00~23:00도 필요하다. 최초 시험 요청에는 없었으나 현재 별도 보완 파일을 확보했다.
- 2018~2025 전체를 월별로 연속 수집할 경우, 맨 앞의 2017-12-31 UTC 16:00~23:00를 별도 보완한다.
- 기온·이슬점 K→°C, 기압 Pa→hPa, 강수 m→mm를 변환한다. 강수는 시간 누적량 합계, 나머지 기본 변수는 일평균이다.
- U/V를 각각 집계한다. 시간별 풍속의 평균과 일평균 U/V의 벡터 크기는 다르다.
- 고정 시군구 경계와 0.25° 격자 셀의 겹침 면적을 EPSG:6933 등면적 좌표계에서 계산해 가중 평균한다. 작은 시군구도 실제 겹침으로 계산하며 중심점 대체나 결측 격자 재정규화는 하지 않는다. 경계가 격자 범위에 완전히 포함되지 않으면 실패한다.
- 한국 기상 기준선을 위한 범위다. 동아시아 전체의 국외 유입 화학수송 계산 영역을 확보한 것은 아니다.

## 자동 수집·변환 실행

[CDS API 안내](https://cds.climate.copernicus.eu/how-to-api)에 따라 로그인·라이선스 동의를 하고 로컬 설정 파일에 `url:`과 개인 `key:`를 저장한다. Windows에서 `.cdsapirc.txt`로 저장했다면 `CDSAPI_RC` 환경변수에 실제 경로를 지정할 수 있다. 파일 생성만 하고 저장하지 않으면 0바이트여서 인증되지 않는다. 토큰은 채팅·소스·문서에 붙여 넣지 않는다.

```powershell
.\.venv-policy\Scripts\python.exe -m pip install -r requirements-policy.txt -r requirements-weather.txt
# 원격 요청 없는 계획 확인
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline.era5_collect --start 2018-01 --end 2025-12
# 이 컴퓨터의 사용자 설정 파일; 다른 환경에서는 실제 경로로 변경
$env:CDSAPI_RC = Join-Path $env:USERPROFILE '.cdsapirc.txt'
# 다운로드 → 원본 검수 → 전체 CSV 변환 (이미 실행 중이면 다시 시작하지 않는다)
.\.venv-policy\Scripts\python.exe -u -X utf8 -m clicomap.pipeline.era5_collect --start 2018-01 --end 2025-12 --workers 2 --run
```

- 동시 요청은 최대 2개다. 요청 ID를 파일에 먼저 저장하고, 재실행 시 기존 ID를 사용한다. 서버에서 실패/만료한 요청을 무한 재접수하지 않는다.
- 원본은 기존 파일의 시간·격자·변수·단위·CRC·SHA-256을 검사해 재사용한다. 내려받는 중에는 `.zip.part`, 검수 완료 후에만 `.zip`으로 바꾼다.
- 제출 직후 ID를 저장하기 전에 프로세스가 끊기면 `submission_uncertain`에서 멈춘다. CDS의 Your requests에서 실제 접수를 확인한 후 복구해야 한다.
- 중복 실행 방지용 `collection.lock`이 있다. 강제 종료 후 남으면 먼저 파일 안 PID에 해당하는 수집 프로세스가 종료됐는지 확인한다. 실행 중인 프로세스의 잠금 파일을 지우지 않는다.
- 전체 실행에는 컴퓨터가 켜져 있고 네트워크가 연결돼 있어야 한다. CDS 대기열·서버 부하에 따라 오래 걸릴 수 있다. 웹페이지를 닫아도 로컬 수집 프로세스 자체가 유지되는 동안에는 계속된다.
- 실패한 파일과 접수 기록은 남긴다. 오류 종류는 기록하지만 인증 헤더·토큰·서명된 다운로드 URL·서버 응답 본문은 로그에 저장하지 않는다.

수집 현황: `clicomap/data/raw/weather/cds/collection_2018-01_2025-12.json`. 월별 `*.collection.json`에는 원격 요청 ID와 검수 상태가 있다. 초기 요청 대기 중에는 통합 현황 파일보다 월별 접수 파일이 먼저 생성될 수 있다. `verified`는 원본 파일 검수 완료이고 일별 패널/모델 검증 완료가 아니다.

## 일별 CSV와 품질 확인

산출물 폴더: `clicomap/data/processed/era5_daily_csv/` (대용량 파일이므로 Git 제외).

| 파일 | 의미 |
|---|---|
| `era5_sgg_daily_kst_2024_01.csv` | 완료된 2024년 1월 월별 CSV |
| `era5_sgg_daily_kst_2024-01_2024-01.csv` | 동일 기간 통합 CSV; 월별 파일과 함께 중복 적재하지 않는다 |
| `era5_sgg_daily_kst_2024-01_2024-01.quality.json` | 7,750행 전체 유효, 시군구 격자 범위, 원본/경계/CSV 해시 |
| `era5_sgg_daily_kst_2018-01_2025-12.csv` | 전체 수집·엄격 검증 통과 후 생성 완료한 최종 통합 CSV |
| `era5_sgg_daily_kst_2018-01_2025-12.quality.json` | 전체 730,500행·유효 행·범위·월별 출처·SHA-256 보고서 |

CSV에는 `sgg_code`, `sgg_name`, `date`, 기온/이슬점(°C), 현지기압(hPa), U/V(m/s), PBLH(m), 일강수(mm), 시간별 풍속 크기의 평균, `hour_count`, `valid_hours`, `quality_flag`, 출처·공간 집계 방식·경계 SHA-256·원본 파일명이 들어간다. UTF-8 BOM으로 저장해 엑셀에서도 한글을 읽기 쉽게 한다.

```powershell
# 내려받은 한 달을 엄격 재변환
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline.era5_cds --start 2024-01 --end 2024-01
# 전체 완료 후 통합 CSV 하나만 기존 weather 파이프라인에 적재
.\.venv-policy\Scripts\python.exe -m clicomap.pipeline weather clicomap/data/processed/era5_daily_csv/era5_sgg_daily_kst_2018-01_2025-12.csv
# 변환 및 수집 재개 안전장치 테스트
.\.venv-policy\Scripts\python.exe -m pytest tests/test_era5_cds.py -q
```

기본 모드는 월별 원본·시작일 보완·모든 지역의 24시간·물리 범위를 검사해 불완전하면 최종 CSV 발행을 중단한다. 별도 `--allow-incomplete`는 개발용이다. 부족한 날짜의 기상값을 모두 비우고 `.partial.csv`로 표시한다. 초기에 생성했던 2024년 1월 `.partial.csv`는 보완 전 기록이며 완성본 대신 적재하지 않는다. 1월 처음에는 7,500/7,750행이 유효했고, 8시간 보완 후 7,750/7,750행이 유효해졌다.

이 검증은 자료 처리의 일관성 검사다. ERA5가 각 시군구의 실제 기상을 정확히 재현한다거나 정책효과가 검증됐다는 뜻은 아니다. 지역 간 유사한 값은 0.25° 원본 해상도에서 자연스럽게 발생할 수 있다. 첫 모델 보류 검증은 09-12 실행했고 ASOS 계절/지역 대조와 오차 보완은 후속 작업이다.

### 자동 검사 실행 기록

2026-09-10: 전체 테스트 **48개 통과**. 이 중 새 CDS 수집·변환 검사는 16개다. KST 월경계·자정·윤년, 강수 합산·단위, 풍속과 평균 벡터의 구분, 격자 면적비, 격자 밖 경계 거부, 결측/비유한 값/음수 강수, 시간 중복·격자 변경·단위 오류, 동일 요청 ID 재개·해시 변조 거부·불확실 접수 재제출 차단, 최대 2개 동시 수집 후 변환, 오류 시 변환 차단과 인증정보 비기록, 기존 weather 적재에서 CDS 출처 보존을 검사했다. 테스트용 NetCDF 생성 중 NumPy 2.5/netCDF4 관련 폐기 예정 API 경고 21개는 남아 있으며 테스트 실패는 아니다. 실제 2024년 1월 CSV 검수는 별도로 통과했다. 전체 8년 자료의 품질 통과를 의미하지 않는다.

시간·강수 해석 참고: [ECMWF ERA5 데이터 문서](https://confluence.ecmwf.int/pages/viewpage.action?pageId=216494465). ERA5-Land와 누적 강수 규칙을 혼동하지 않는다.
