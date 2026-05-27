-- =====================================================================
-- ClicoMap Layer 3 — Wide Model View
-- =====================================================================
-- 실행: duckdb clicomap.duckdb < 02_create_view.sql
-- 전제: 01_create_tables.sql 이 먼저 실행되어 var_panel_long 이 존재해야 함.
--
-- panel_wide_view 는 var_panel_long 의 PIVOT 결과.
-- 저장하지 않음 (VIEW). var_panel_long 갱신 시 자동 반영.
--
-- 모델 학습 직전 사용:
--   df = con.execute("SELECT * FROM panel_wide_view WHERE year >= 2015").df()
--
-- ⚠️ 변수 추가 시:
--   variable_catalog 에 INSERT 한 후, 이 VIEW 정의의 컬럼을 함께 갱신.
--   (또는 03_dynamic_pivot.py 의 동적 PIVOT 함수 사용)
-- =====================================================================

CREATE OR REPLACE VIEW panel_wide_view AS
SELECT
    sgg_code,
    year,
    -- ─ 종속변수 ─
    MAX(CASE WHEN var_id = 'TGT' THEN value END) AS pm25,

    -- ─ 기상 M1-M9 ─
    MAX(CASE WHEN var_id = 'M1' THEN value END) AS pblh,
    MAX(CASE WHEN var_id = 'M2' THEN value END) AS wind_speed,
    MAX(CASE WHEN var_id = 'M3' THEN value END) AS precipitation,
    MAX(CASE WHEN var_id = 'M4' THEN value END) AS rh,
    MAX(CASE WHEN var_id = 'M5' THEN value END) AS temperature,
    MAX(CASE WHEN var_id = 'M6' THEN value END) AS mslp,
    MAX(CASE WHEN var_id = 'M7' THEN value END) AS v850,
    MAX(CASE WHEN var_id = 'M8' THEN value END) AS dust_days,
    MAX(CASE WHEN var_id = 'M9' THEN value END) AS ventilation_coef,

    -- ─ 2차 생성 전구체 C1-C5 ─
    MAX(CASE WHEN var_id = 'C1' THEN value END) AS nox_emission,
    MAX(CASE WHEN var_id = 'C2' THEN value END) AS sox_emission,
    MAX(CASE WHEN var_id = 'C3' THEN value END) AS nh3_emission,
    MAX(CASE WHEN var_id = 'C4' THEN value END) AS voc_emission,
    MAX(CASE WHEN var_id = 'C5' THEN value END) AS nh3_concentration,

    -- ─ 정책 통제 P1-P10 ─
    MAX(CASE WHEN var_id = 'P1' THEN value END) AS pop_density,
    MAX(CASE WHEN var_id = 'P2' THEN value END) AS vehicle_count,
    MAX(CASE WHEN var_id = 'P3' THEN value END) AS industrial_area,
    MAX(CASE WHEN var_id = 'P4' THEN value END) AS construction_area,
    MAX(CASE WHEN var_id = 'P5' THEN value END) AS road_area,
    MAX(CASE WHEN var_id = 'P6' THEN value END) AS forest_area,
    MAX(CASE WHEN var_id = 'P7' THEN value END) AS livestock_count,
    MAX(CASE WHEN var_id = 'P8' THEN value END) AS agriculture_area,
    MAX(CASE WHEN var_id = 'P9' THEN value END) AS energy_consumption,
    MAX(CASE WHEN var_id = 'P10' THEN value END) AS port_proximity,

    -- ─ 국외 유입 L1-L4 ─
    MAX(CASE WHEN var_id = 'L1' THEN value END) AS lrtt_baengnyeong,
    MAX(CASE WHEN var_id = 'L2' THEN value END) AS lrtt_china_avg,
    MAX(CASE WHEN var_id = 'L3' THEN value END) AS hysplit_origin_score,
    MAX(CASE WHEN var_id = 'L4' THEN value END) AS aod_satellite
FROM var_panel_long
GROUP BY sgg_code, year;

COMMENT ON VIEW panel_wide_view IS
    'Layer 3. var_panel_long PIVOT. 모델 학습 직전 사용. 변수 추가 시 이 VIEW 도 갱신.';


-- =====================================================================
-- 보조 VIEW — 메타플래그 추적용 (정직성 KPI)
-- =====================================================================

-- 시군구·연도별 보간/lag 의존도
CREATE OR REPLACE VIEW v_panel_quality AS
SELECT
    sgg_code,
    year,
    COUNT(*) AS n_variables,
    SUM(CASE WHEN value IS NULL THEN 1 ELSE 0 END) AS n_missing,
    AVG(CAST(is_interpolated AS DOUBLE)) AS interp_rate,
    AVG(CAST(is_lagged_value AS DOUBLE)) AS lag_rate,
    AVG(CAST(is_aggregated   AS DOUBLE)) AS agg_rate
FROM var_panel_long
GROUP BY sgg_code, year;

COMMENT ON VIEW v_panel_quality IS '시군구·연도별 데이터 품질 요약. 한계 명시 자동 생성용.';


-- 변수별 결측률
CREATE OR REPLACE VIEW v_variable_coverage AS
SELECT
    v.var_id,
    v.var_name,
    v.category,
    v.tier,
    p.year,
    COUNT(DISTINCT p.sgg_code) AS sgg_covered,
    SUM(CASE WHEN p.value IS NULL THEN 1 ELSE 0 END) AS n_missing,
    AVG(CASE WHEN p.value IS NULL THEN 1.0 ELSE 0 END) AS missing_rate
FROM variable_catalog v
LEFT JOIN var_panel_long p ON v.var_id = p.var_id
GROUP BY v.var_id, v.var_name, v.category, v.tier, p.year;

COMMENT ON VIEW v_variable_coverage IS '변수별 결측률. KPI: missing_rate < 0.1.';
