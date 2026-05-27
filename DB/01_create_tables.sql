-- =====================================================================
-- ClicoMap DuckDB Schema v1.0 — Table Creation
-- =====================================================================
-- 실행: duckdb clicomap.duckdb < 01_create_tables.sql
-- 또는: con.execute(open("01_create_tables.sql").read())
--
-- DBML(schema.dbml) → DuckDB DDL 변환본.
-- DuckDB는 DEFAULT now(), AUTO INCREMENT(SEQUENCE), CHECK 제약 모두 지원.
-- 순서 중요: 마스터 → 매핑 → Raw → Long → 모델 → 시나리오 → 운영
-- =====================================================================

-- 외래키 참조 순서 보장을 위해 IF EXISTS DROP 후 재생성하지 않음.
-- 처음 실행 시에만 사용. 재생성 필요 시 별도 DROP 스크립트 작성.


-- =====================================================================
-- 0. 마스터 / 매핑 / 카탈로그
-- =====================================================================

CREATE TABLE IF NOT EXISTS sgg_master (
    sgg_code       VARCHAR PRIMARY KEY,
    sido_code      VARCHAR NOT NULL,
    sido_name      VARCHAR NOT NULL,
    sgg_name       VARCHAR NOT NULL,
    area_km2       DOUBLE,
    centroid_lat   DOUBLE,
    centroid_lon   DOUBLE,
    is_active      BOOLEAN DEFAULT TRUE,
    effective_from DATE,
    effective_to   DATE
);
COMMENT ON TABLE sgg_master IS '226개 시군구 마스터. 모든 변수의 join key.';

CREATE INDEX IF NOT EXISTS idx_sgg_master_sido ON sgg_master(sido_code);


CREATE TABLE IF NOT EXISTS sgg_alias (
    old_sgg_name VARCHAR PRIMARY KEY,
    new_sgg_code VARCHAR NOT NULL REFERENCES sgg_master(sgg_code),
    changed_date DATE    NOT NULL,
    reason       VARCHAR
);
COMMENT ON TABLE sgg_alias IS '폐지된 시군구명 → 현재 sgg_code 매핑 (예: 충북_청원군 → 충북_청주시).';


CREATE TABLE IF NOT EXISTS source_catalog (
    source_id     VARCHAR PRIMARY KEY,
    source_name   VARCHAR NOT NULL,
    url           VARCHAR,
    api_endpoint  VARCHAR,
    requires_auth BOOLEAN,
    rate_limit    VARCHAR,
    license       VARCHAR,
    contact       VARCHAR
);
COMMENT ON TABLE source_catalog IS '데이터 출처 카탈로그. 가입·API 한도 추적.';


CREATE TABLE IF NOT EXISTS variable_catalog (
    var_id              VARCHAR PRIMARY KEY,
    var_name            VARCHAR NOT NULL,
    category            VARCHAR NOT NULL CHECK (category IN ('target','meteorology','precursor','policy','foreign')),
    unit                VARCHAR NOT NULL,
    raw_resolution      VARCHAR NOT NULL CHECK (raw_resolution IN ('hourly','daily','monthly','quarterly','yearly','5yearly')),
    spatial_scope       VARCHAR NOT NULL CHECK (spatial_scope IN ('station','sgg','grid','national')),
    source_id           VARCHAR NOT NULL REFERENCES source_catalog(source_id),
    tier                INTEGER NOT NULL CHECK (tier IN (1, 2, 3)),
    expected_sign       VARCHAR CHECK (expected_sign IN ('+','-','complex')),
    reference_doi       VARCHAR,
    is_simulation_input BOOLEAN DEFAULT FALSE,
    notes               TEXT
);
COMMENT ON TABLE variable_catalog IS 'DATA.md 의 30개 변수 메타 단일 진실 공급원.';


CREATE TABLE IF NOT EXISTS station_master (
    station_code   VARCHAR PRIMARY KEY,
    station_name   VARCHAR NOT NULL,
    sgg_code       VARCHAR NOT NULL REFERENCES sgg_master(sgg_code),
    lat            DOUBLE,
    lon            DOUBLE,
    station_type   VARCHAR,
    is_active      BOOLEAN DEFAULT TRUE,
    effective_from DATE,
    effective_to   DATE
);
COMMENT ON TABLE station_master IS 'PM2.5·NH3 측정소. 공간조인 결과 1회성 저장.';

CREATE INDEX IF NOT EXISTS idx_station_sgg ON station_master(sgg_code);
CREATE INDEX IF NOT EXISTS idx_station_type ON station_master(station_type);


CREATE TABLE IF NOT EXISTS asos_station_master (
    asos_id        VARCHAR PRIMARY KEY,
    asos_name      VARCHAR NOT NULL,
    lat            DOUBLE,
    lon            DOUBLE,
    elevation_m    DOUBLE,
    effective_from DATE,
    effective_to   DATE
);
COMMENT ON TABLE asos_station_master IS 'KMA ASOS 102 개소.';


CREATE TABLE IF NOT EXISTS sgg_asos_mapping (
    sgg_code    VARCHAR NOT NULL REFERENCES sgg_master(sgg_code),
    asos_id     VARCHAR NOT NULL REFERENCES asos_station_master(asos_id),
    distance_km DOUBLE,
    is_primary  BOOLEAN DEFAULT FALSE,
    PRIMARY KEY (sgg_code, asos_id)
);
COMMENT ON TABLE sgg_asos_mapping IS 'ASOS 102 → 시군구 226 최근접 매핑 (1:N).';

CREATE INDEX IF NOT EXISTS idx_sgg_asos_sgg ON sgg_asos_mapping(sgg_code);


CREATE TABLE IF NOT EXISTS era5_grid_master (
    grid_id VARCHAR PRIMARY KEY,
    lat     DOUBLE NOT NULL,
    lon     DOUBLE NOT NULL
);
COMMENT ON TABLE era5_grid_master IS 'ERA5 한국 영토 0.25° 격자 약 80개.';


CREATE TABLE IF NOT EXISTS sgg_era5_mapping (
    sgg_code VARCHAR NOT NULL REFERENCES sgg_master(sgg_code),
    grid_id  VARCHAR NOT NULL REFERENCES era5_grid_master(grid_id),
    weight   DOUBLE,
    PRIMARY KEY (sgg_code, grid_id)
);
COMMENT ON TABLE sgg_era5_mapping IS '시군구별 ERA5 격자 IDW 가중치 (합=1).';

CREATE INDEX IF NOT EXISTS idx_sgg_era5_sgg ON sgg_era5_mapping(sgg_code);


-- =====================================================================
-- 1. LAYER 1 — Raw (시간/일 단위 완전 보존)
-- =====================================================================

CREATE TABLE IF NOT EXISTS raw_pm25_hourly (
    station_code VARCHAR    NOT NULL REFERENCES station_master(station_code),
    obs_datetime TIMESTAMP  NOT NULL,
    pm25         DOUBLE,
    pm10         DOUBLE,
    data_grade   VARCHAR,
    source_file  VARCHAR,
    fetched_at   TIMESTAMP  DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (station_code, obs_datetime)
);
COMMENT ON TABLE raw_pm25_hourly IS 'TGT. 한국환경공단 최종확정 시간 단위 보존.';

CREATE INDEX IF NOT EXISTS idx_pm25_dt ON raw_pm25_hourly(obs_datetime);


CREATE TABLE IF NOT EXISTS raw_asos_hourly (
    asos_id        VARCHAR    NOT NULL REFERENCES asos_station_master(asos_id),
    obs_datetime   TIMESTAMP  NOT NULL,
    wind_speed     DOUBLE,
    wind_direction DOUBLE,
    precipitation  DOUBLE,
    rh             DOUBLE,
    temperature    DOUBLE,
    mslp           DOUBLE,
    is_dust_day    BOOLEAN,
    source_file    VARCHAR,
    fetched_at     TIMESTAMP  DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (asos_id, obs_datetime)
);
COMMENT ON TABLE raw_asos_hourly IS 'M2~M6, M8. ASOS 시간 단위 원천.';


CREATE TABLE IF NOT EXISTS raw_era5_hourly (
    grid_id      VARCHAR    NOT NULL REFERENCES era5_grid_master(grid_id),
    obs_datetime TIMESTAMP  NOT NULL,
    pblh         DOUBLE,
    v850         DOUBLE,
    source_file  VARCHAR,
    fetched_at   TIMESTAMP  DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (grid_id, obs_datetime)
);
COMMENT ON TABLE raw_era5_hourly IS 'M1, M7. ECMWF ERA5 한국 격자 80개.';


CREATE TABLE IF NOT EXISTS raw_lrtt_baengnyeong_hourly (
    obs_datetime TIMESTAMP  PRIMARY KEY,
    pm25         DOUBLE,
    source_file  VARCHAR,
    fetched_at   TIMESTAMP  DEFAULT CURRENT_TIMESTAMP
);
COMMENT ON TABLE raw_lrtt_baengnyeong_hourly IS 'L1. 백령도 단일 측정소.';


CREATE TABLE IF NOT EXISTS raw_lrtt_china_hourly (
    city_name    VARCHAR    NOT NULL,
    obs_datetime TIMESTAMP  NOT NULL,
    pm25         DOUBLE,
    source_id    VARCHAR    DEFAULT 'openaq',
    fetched_at   TIMESTAMP  DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (city_name, obs_datetime)
);
COMMENT ON TABLE raw_lrtt_china_hourly IS 'L2. OpenAQ 중국 5도시 PM2.5.';


CREATE TABLE IF NOT EXISTS raw_population_monthly (
    sgg_code    VARCHAR  NOT NULL REFERENCES sgg_master(sgg_code),
    year_month  DATE     NOT NULL,
    population  INTEGER,
    households  INTEGER,
    source_file VARCHAR,
    fetched_at  TIMESTAMP  DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (sgg_code, year_month)
);
COMMENT ON TABLE raw_population_monthly IS 'P1 원천. 월말 기준. 연 평균으로 var_panel_long 적재.';


-- =====================================================================
-- 2. LAYER 2 — Long Tidy (single source of truth)
-- =====================================================================

CREATE TABLE IF NOT EXISTS var_panel_long (
    sgg_code        VARCHAR  NOT NULL REFERENCES sgg_master(sgg_code),
    year            INTEGER  NOT NULL,
    var_id          VARCHAR  NOT NULL REFERENCES variable_catalog(var_id),
    value           DOUBLE,
    is_interpolated BOOLEAN  DEFAULT FALSE,
    is_lagged_value BOOLEAN  DEFAULT FALSE,
    is_aggregated   BOOLEAN  DEFAULT FALSE,
    source_id       VARCHAR  REFERENCES source_catalog(source_id),
    source_file     VARCHAR,
    quality_flag    VARCHAR  CHECK (quality_flag IN ('OK','PARTIAL','PROXY','MISSING')),
    ingested_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    ingested_by     VARCHAR,
    PRIMARY KEY (sgg_code, year, var_id)
);
COMMENT ON TABLE var_panel_long IS 'single source of truth. 새 변수 = INSERT 한 줄, ALTER 불필요.';

CREATE INDEX IF NOT EXISTS idx_long_var ON var_panel_long(var_id);
CREATE INDEX IF NOT EXISTS idx_long_year_var ON var_panel_long(year, var_id);
CREATE INDEX IF NOT EXISTS idx_long_source ON var_panel_long(source_id);


-- =====================================================================
-- 3. 모델 학습 결과 / 검증 결과
-- =====================================================================
-- SEQUENCE 는 AUTO INCREMENT 컬럼에 필요 (DuckDB 표준 방식)

CREATE SEQUENCE IF NOT EXISTS seq_validation_results;
CREATE SEQUENCE IF NOT EXISTS seq_vif_diagnostics;
CREATE SEQUENCE IF NOT EXISTS seq_scenario_runs;
CREATE SEQUENCE IF NOT EXISTS seq_coverage_report;
CREATE SEQUENCE IF NOT EXISTS seq_api_call_log;


CREATE TABLE IF NOT EXISTS model_registry (
    model_id        VARCHAR PRIMARY KEY,
    model_name      VARCHAR NOT NULL CHECK (model_name IN ('ols','panel_ols','xgboost','prophet','stacking')),
    phase           INTEGER NOT NULL CHECK (phase IN (1, 2)),
    trained_at      TIMESTAMP,
    training_period VARCHAR,
    test_period     VARCHAR,
    rmse            DOUBLE,
    mae             DOUBLE,
    r2              DOUBLE,
    feature_set     TEXT,
    hyperparams     TEXT,
    notes           TEXT,
    is_current      BOOLEAN DEFAULT FALSE
);
COMMENT ON TABLE model_registry IS '5개 모델의 학습 이력. Section E (모델 비교) 원천.';

CREATE INDEX IF NOT EXISTS idx_model_name ON model_registry(model_name);
CREATE INDEX IF NOT EXISTS idx_model_current ON model_registry(model_name, is_current);


CREATE TABLE IF NOT EXISTS panel_coefficients (
    model_id  VARCHAR NOT NULL REFERENCES model_registry(model_id),
    var_id    VARCHAR NOT NULL REFERENCES variable_catalog(var_id),
    beta      DOUBLE  NOT NULL,
    std_error DOUBLE,
    p_value   DOUBLE,
    ci_lower  DOUBLE,
    ci_upper  DOUBLE,
    PRIMARY KEY (model_id, var_id)
);
COMMENT ON TABLE panel_coefficients IS 'PanelOLS β계수. 시뮬레이션 핵심: ΔPM2.5 = Σ(Δvar × β).';


CREATE TABLE IF NOT EXISTS bau_predictions (
    sgg_code      VARCHAR NOT NULL REFERENCES sgg_master(sgg_code),
    year          INTEGER NOT NULL,
    pm25_bau      DOUBLE  NOT NULL,
    pm25_lower_ci DOUBLE,
    pm25_upper_ci DOUBLE,
    model_id      VARCHAR REFERENCES model_registry(model_id),
    predicted_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (sgg_code, year)
);
COMMENT ON TABLE bau_predictions IS '시군구 × 미래연 BAU. 시뮬레이션 출발점.';


CREATE TABLE IF NOT EXISTS meta_weights (
    sgg_code       VARCHAR NOT NULL REFERENCES sgg_master(sgg_code),
    model_id       VARCHAR NOT NULL REFERENCES model_registry(model_id),
    weight_panel   DOUBLE,
    weight_xgb     DOUBLE,
    weight_prophet DOUBLE,
    intercept      DOUBLE,
    PRIMARY KEY (sgg_code, model_id)
);
COMMENT ON TABLE meta_weights IS 'Stacking 메타가중치. 검증 2: 시군구별 std > 0.1 ?';


CREATE TABLE IF NOT EXISTS validation_results (
    result_id     INTEGER PRIMARY KEY DEFAULT nextval('seq_validation_results'),
    hypothesis_id VARCHAR NOT NULL,
    metric_name   VARCHAR NOT NULL,
    metric_value  DOUBLE,
    threshold     DOUBLE,
    passed        BOOLEAN,
    evaluated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    model_id      VARCHAR REFERENCES model_registry(model_id),
    notes         TEXT
);
COMMENT ON TABLE validation_results IS '학술 기여 검증 1·2·3 + VIF + Fallback 평가 이력.';

CREATE INDEX IF NOT EXISTS idx_val_hyp ON validation_results(hypothesis_id);
CREATE INDEX IF NOT EXISTS idx_val_hyp_date ON validation_results(hypothesis_id, evaluated_at);


CREATE TABLE IF NOT EXISTS vif_diagnostics (
    diagnosis_id INTEGER PRIMARY KEY DEFAULT nextval('seq_vif_diagnostics'),
    var_id       VARCHAR NOT NULL REFERENCES variable_catalog(var_id),
    vif          DOUBLE  NOT NULL,
    feature_set  TEXT,
    diagnosed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    is_excluded  BOOLEAN DEFAULT FALSE
);
COMMENT ON TABLE vif_diagnostics IS '다중공선성 진단. VIF >= 10 시 제외 검토.';

CREATE INDEX IF NOT EXISTS idx_vif_var ON vif_diagnostics(var_id);
CREATE INDEX IF NOT EXISTS idx_vif_date ON vif_diagnostics(diagnosed_at);


-- =====================================================================
-- 4. 시나리오 / 시뮬레이션
-- =====================================================================

CREATE TABLE IF NOT EXISTS scenario_runs (
    scenario_id INTEGER PRIMARY KEY DEFAULT nextval('seq_scenario_runs'),
    session_id  VARCHAR,
    preset_name VARCHAR,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    model_id    VARCHAR REFERENCES model_registry(model_id),
    notes       TEXT
);
COMMENT ON TABLE scenario_runs IS '사용자 시나리오 실행 이력.';


CREATE TABLE IF NOT EXISTS scenario_inputs (
    scenario_id INTEGER NOT NULL REFERENCES scenario_runs(scenario_id),
    var_id      VARCHAR NOT NULL REFERENCES variable_catalog(var_id),
    delta_value DOUBLE  NOT NULL,
    delta_pct   DOUBLE,
    PRIMARY KEY (scenario_id, var_id)
);
COMMENT ON TABLE scenario_inputs IS 'Δvar 입력값. B = BAU + Σ(Δvar × β) 의 Δvar.';


CREATE TABLE IF NOT EXISTS scenario_results (
    scenario_id   INTEGER NOT NULL REFERENCES scenario_runs(scenario_id),
    sgg_code      VARCHAR NOT NULL REFERENCES sgg_master(sgg_code),
    year          INTEGER NOT NULL,
    pm25_bau      DOUBLE,
    pm25_scenario DOUBLE,
    delta_pm25    DOUBLE,
    PRIMARY KEY (scenario_id, sgg_code, year)
);
COMMENT ON TABLE scenario_results IS '시뮬레이션 결과. 지도 ΔPM2.5 choropleth 원천.';

CREATE INDEX IF NOT EXISTS idx_scen_sgg ON scenario_results(sgg_code);


-- =====================================================================
-- 5. 운영 / 품질 모니터링
-- =====================================================================

CREATE TABLE IF NOT EXISTS coverage_report (
    report_id        INTEGER PRIMARY KEY DEFAULT nextval('seq_coverage_report'),
    var_id           VARCHAR NOT NULL REFERENCES variable_catalog(var_id),
    year             INTEGER,
    sgg_total        INTEGER DEFAULT 226,
    sgg_observed     INTEGER,
    sgg_interpolated INTEGER,
    sgg_missing      INTEGER,
    coverage_rate    DOUBLE,
    reported_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
COMMENT ON TABLE coverage_report IS 'KPI: 시군구 결측 < 10%.';

CREATE INDEX IF NOT EXISTS idx_cov_var_year ON coverage_report(var_id, year);
CREATE INDEX IF NOT EXISTS idx_cov_date ON coverage_report(reported_at);


CREATE TABLE IF NOT EXISTS api_call_log (
    log_id         INTEGER PRIMARY KEY DEFAULT nextval('seq_api_call_log'),
    source_id      VARCHAR REFERENCES source_catalog(source_id),
    endpoint       VARCHAR,
    called_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    http_status    INTEGER,
    retry_count    INTEGER DEFAULT 0,
    bytes_received INTEGER,
    notes          TEXT
);
COMMENT ON TABLE api_call_log IS '에어코리아 일 500건 한도 모니터링.';

CREATE INDEX IF NOT EXISTS idx_api_source ON api_call_log(source_id);
CREATE INDEX IF NOT EXISTS idx_api_date ON api_call_log(called_at);
