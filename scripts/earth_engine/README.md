# Earth Engine ERA5 내보내기

1. 루트에서 `python -m clicomap.pipeline ee-boundaries` 실행. 생성된 `clicomap/data/earth_engine/clicomap_sgg.zip`을 준비한다.
2. [Code Editor](https://code.earthengine.google.com/)에서 EE 프로젝트를 선택하고 Assets → NEW → Shape files로 ZIP 업로드한다. 기존 GeoJSON 직접 업로드 안내는 수정되었다.
3. `export_era5_sgg_daily.js`의 `SGG_ASSET`에 업로드 결과 ID를 넣고 실행한다.
4. 기본값은 2024년 1월 한 작업이다. Tasks에서 Run한 뒤 Drive의 `ClicoMap_ERA5_SGG_Daily`에서 CSV를 받는다.
5. 확인 후 `YEARS = [2018,2019,2020,2021,2022,2023,2024,2025]`, `MONTHS = [1,2,3,4,5,6,7,8,9,10,11,12]`로 변경한다. 연도별로 나누어 실행해도 된다.
6. 원본 CSV를 `clicomap/data/raw/weather/`에 보관하고 `python -m clicomap.pipeline weather 파일1.csv 파일2.csv`로 적재한다.

연 단위 작업을 월 단위로 줄였고 KST 날짜·24시간 유효성·원본 격자·작은 폴리곤 대체 여부를 명시한다. 250개 시군구 기준 완전한 달은 `250 × 일수` 행이다. 기존 UTC 일평균 파일은 KST로 이름만 바꿔 사용할 수 없으므로 다시 추출한다.

PM2.5의 01~24시 표기와 맞춰 하루 01:00~다음 날 00:00 KST 표본을 집계한다. 강수량은 해당 24개 직전 한 시간 누적량의 합계(mm), 나머지는 평균이다. `wind_speed_mean_ms`는 시간별 풍속의 평균으로, 평균 U/V의 벡터 크기와 다르다.

원본 격자 폴리곤 평균이 없는 작은 지역은 중심점의 원본 격자 값을 쓰고 `aggregation=centroid_grid_fallback`을 남긴다. 유효시간이 24 미만인 값은 학습에서 제외한다. 시군구 결과가 250행이어도 기상 정보가 시군구 해상도의 독립 관측이 되는 것은 아니다.

EE 등록·프로젝트 권한·Asset 업로드 및 실제 Export 실행은 사용자 계정에서 필요하다. 로컬 문법 검사를 통과했지만 원격 내보내기 성공을 의미하지 않는다. 850hPa 바람은 이 단일면 컬렉션에 포함되지 않는다.

출처: [ERA5 Hourly](https://developers.google.com/earth-engine/datasets/catalog/ECMWF_ERA5_HOURLY), [지원 업로드 형식](https://developers.google.com/earth-engine/guides/table_upload), [영역 통계](https://developers.google.com/earth-engine/guides/reducers_reduce_region).
