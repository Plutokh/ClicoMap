# Earth Engine ERA5 내보내기

`export_era5_sgg_daily.js`는 Google Earth Engine에서 ERA5 시간자료를 `시군구 × 일` 평균 CSV로 내보낸다.

1. [Earth Engine Code Editor](https://code.earthengine.google.com/)에 로그인한다.
2. **Assets → NEW → Table upload**에서 `clicomap/data/static/sgg.geojson`를 업로드한다.
3. 생성된 Asset ID를 스크립트 맨 위 `SGG_ASSET`에 넣는다.
4. 스크립트 전체를 Code Editor에 붙여 넣고 **Run**을 누른다.
5. **Tasks** 탭에서 `era5_sgg_daily_2018`부터 `era5_sgg_daily_2025`까지 각각 **Run**한다.
6. Google Drive의 `ClicoMap_ERA5_SGG_Daily` 폴더에서 CSV 8개를 내려받아 `clicomap/data/raw/weather/`에 보관한다.

각 CSV는 약 `226개 시군구 × 365/366일` 행이다. 처음에는 `YEARS = [2024]`로 한 해만 실행해 Asset ID·권한·출력 컬럼을 확인한 뒤 전체 기간으로 되돌리는 것을 권장한다.

포함 변수는 `temperature_2m_c`, `dewpoint_temperature_2m_c`, `surface_pressure_hpa`, `u10_ms`, `v10_ms`, `wind_speed_vector_mean_ms`, `pblh_m`, `precipitation_mm`이다. 풍향은 `u10_ms`와 `v10_ms`로 후처리하며, 풍속은 두 평균 성분의 벡터 크기다.

원천은 [ECMWF/ERA5/HOURLY](https://developers.google.com/earth-engine/datasets/catalog/ECMWF_ERA5_HOURLY)이다. 자료 인용·이용 조건은 해당 공식 카탈로그와 Copernicus C3S 라이선스를 따른다.
