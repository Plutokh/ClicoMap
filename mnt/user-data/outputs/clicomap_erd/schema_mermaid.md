# ClicoMap DB Schema — Mermaid ERD

> GitHub README, Notion, Obsidian 등에서 자동 렌더링됩니다.
> DBML 원본은 `schema.dbml` 참고.

## 0. 전체 구조 (3-Layer 개요)

```mermaid
flowchart TB
    subgraph L1["🟦 Layer 1 — Raw (시간/일 단위 보존)"]
        direction LR
        R1[raw_pm25_hourly]
        R2[raw_asos_hourly]
        R3[raw_era5_hourly]
        R4[raw_lrtt_baengnyeong_hourly]
        R5[raw_lrtt_china_hourly]
        R6[raw_population_monthly]
    end

    subgraph L2["🟩 Layer 2 — Long Tidy (single source of truth)"]
        direction LR
        LONG[var_panel_long<br/>sgg × year × var_id]
    end

    subgraph L3["🟨 Layer 3 — Wide Model View (DuckDB VIEW, 저장 안함)"]
        direction LR
        WIDE[panel_wide_view<br/>sgg × year × 30 columns]
    end

    subgraph MODEL["🟪 Model & Validation"]
        direction LR
        MR[model_registry]
        PC[panel_coefficients]
        BAU[bau_predictions]
        MW[meta_weights]
        VR[validation_results]
        VIF[vif_diagnostics]
    end

    subgraph SCEN["🟧 Scenario (Phase 2)"]
        direction LR
        SR[scenario_runs]
        SI[scenario_inputs]
        SRES[scenario_results]
    end

    L1 -->|집계·보간| L2
    L2 -->|PIVOT VIEW| L3
    L3 -->|학습| MODEL
    MODEL -->|β계수·BAU| SCEN
```

---

## 1. 마스터·매핑 테이블 (모든 변수의 join key)

```mermaid
erDiagram
    sgg_master ||--o{ station_master : "공간조인"
    sgg_master ||--o{ sgg_asos_mapping : "최근접"
    sgg_master ||--o{ sgg_era5_mapping : "IDW"
    sgg_master ||--o{ sgg_alias : "이전 명칭"
    asos_station_master ||--o{ sgg_asos_mapping : ""
    era5_grid_master ||--o{ sgg_era5_mapping : ""
    source_catalog ||--o{ variable_catalog : "출처"

    sgg_master {
        varchar sgg_code PK "KOSIS 5자리"
        varchar sido_code
        varchar sgg_name
        double area_km2
        double centroid_lat
        double centroid_lon
        boolean is_active
    }
    station_master {
        varchar station_code PK
        varchar sgg_code FK
        varchar station_type
        date effective_from
        date effective_to
    }
    asos_station_master {
        varchar asos_id PK "KMA 지점번호"
        double lat
        double lon
    }
    era5_grid_master {
        varchar grid_id PK "0.25° 격자"
        double lat
        double lon
    }
    sgg_alias {
        varchar old_sgg_name PK "예 충북_청원군"
        varchar new_sgg_code FK
        date changed_date
    }
    sgg_asos_mapping {
        varchar sgg_code PK_FK
        varchar asos_id PK_FK
        double distance_km
        boolean is_primary
    }
    sgg_era5_mapping {
        varchar sgg_code PK_FK
        varchar grid_id PK_FK
        double weight "IDW 가중치"
    }
    variable_catalog {
        varchar var_id PK "TGT M1-M9 C1-C5 P1-P10 L1-L4"
        varchar category
        varchar raw_resolution
        int tier
        boolean is_simulation_input
    }
    source_catalog {
        varchar source_id PK
        varchar url
        varchar rate_limit
    }
```

---

## 2. Layer 1 — Raw 원천 (시간/일 단위 완전 보존)

```mermaid
erDiagram
    station_master ||--o{ raw_pm25_hourly : "측정"
    asos_station_master ||--o{ raw_asos_hourly : "관측"
    era5_grid_master ||--o{ raw_era5_hourly : "격자"
    sgg_master ||--o{ raw_population_monthly : "월 인구"

    raw_pm25_hourly {
        varchar station_code PK_FK
        timestamp obs_datetime PK
        double pm25 "결측 NULL"
        double pm10
        varchar data_grade
        varchar source_file
    }
    raw_asos_hourly {
        varchar asos_id PK_FK
        timestamp obs_datetime PK
        double wind_speed "M2"
        double precipitation "M3"
        double rh "M4"
        double temperature "M5"
        double mslp "M6"
        boolean is_dust_day "M8"
    }
    raw_era5_hourly {
        varchar grid_id PK_FK
        timestamp obs_datetime PK
        double pblh "M1"
        double v850 "M7"
    }
    raw_lrtt_baengnyeong_hourly {
        timestamp obs_datetime PK
        double pm25 "L1"
    }
    raw_lrtt_china_hourly {
        varchar city_name PK
        timestamp obs_datetime PK
        double pm25 "L2"
    }
    raw_population_monthly {
        varchar sgg_code PK_FK
        date year_month PK
        int population "P1 원천"
    }
```

---

## 3. Layer 2 — Long Tidy (핵심 테이블)

```mermaid
erDiagram
    sgg_master ||--o{ var_panel_long : ""
    variable_catalog ||--o{ var_panel_long : ""
    source_catalog ||--o{ var_panel_long : ""

    var_panel_long {
        varchar sgg_code PK_FK
        int year PK
        varchar var_id PK_FK
        double value "결측 NaN"
        boolean is_interpolated "산림 5년→연 등"
        boolean is_lagged_value "CAPSS 2-3년 lag"
        boolean is_aggregated "분기→연 등"
        varchar source_id FK
        varchar quality_flag "OK PARTIAL PROXY MISSING"
        varchar source_file
        timestamp ingested_at
        varchar ingested_by "스크립트 버전"
    }
```

**왜 이 구조인가**
- 새 변수 추가 = `INSERT` 한 줄. `ALTER TABLE` 불필요.
- VIF 진단, 결측률 추적, source 감사가 SQL 한 줄로 끝남.
- Wide 패널은 이 위의 `PIVOT VIEW`로 매번 자동 생성.

---

## 4. Layer 3 — Wide Model View (학습 직전 형태)

```mermaid
erDiagram
    panel_wide_view {
        varchar sgg_code PK "VIEW only 실제 테이블 아님"
        int year PK
        double pm25 "TGT 종속변수"
        double pblh "M1 기상"
        double wind_speed "M2"
        double precipitation "M3"
        double rh "M4"
        double temperature "M5"
        double mslp "M6"
        double v850 "M7"
        double nox_emission "C1 전구체"
        double sox_emission "C2"
        double nh3_emission "C3"
        double pop_density "P1 정책"
        double vehicle_count "P2"
        double industrial_area "P3"
        double construction_area "P4"
        double road_area "P5"
        double forest_area "P6"
        double lrtt_baengnyeong "L1 국외"
        double lrtt_china_avg "L2"
    }
```

> ⚠️ 실제 테이블 아님. DuckDB `VIEW`로 `var_panel_long` PIVOT.
> PanelOLS·XGBoost 학습 직전 `con.execute("SELECT * FROM panel_wide_view").df()` 한 줄로 DataFrame.

---

## 5. 모델 학습·검증 결과

```mermaid
erDiagram
    model_registry ||--o{ panel_coefficients : ""
    model_registry ||--o{ bau_predictions : ""
    model_registry ||--o{ meta_weights : ""
    model_registry ||--o{ validation_results : ""
    sgg_master ||--o{ bau_predictions : ""
    sgg_master ||--o{ meta_weights : ""
    variable_catalog ||--o{ panel_coefficients : ""
    variable_catalog ||--o{ vif_diagnostics : ""

    model_registry {
        varchar model_id PK "panel_ols_v1_20260601"
        varchar model_name "ols panel_ols xgb prophet stacking"
        int phase
        double rmse
        double mae
        double r2
        boolean is_current
    }
    panel_coefficients {
        varchar model_id PK_FK
        varchar var_id PK_FK
        double beta "시뮬레이션 핵심"
        double std_error
        double p_value
        double ci_lower
        double ci_upper
    }
    bau_predictions {
        varchar sgg_code PK_FK
        int year PK
        double pm25_bau "앙상블 예측"
        double pm25_lower_ci
        double pm25_upper_ci
        varchar model_id FK
    }
    meta_weights {
        varchar sgg_code PK_FK
        varchar model_id PK_FK
        double weight_panel "α1"
        double weight_xgb "α2"
        double weight_prophet "α3"
        double intercept "α0"
    }
    validation_results {
        int result_id PK
        varchar hypothesis_id "H1 H2 H3 VIF FALLBACK"
        double metric_value
        double threshold
        boolean passed
    }
    vif_diagnostics {
        int diagnosis_id PK
        varchar var_id FK
        double vif
        boolean is_excluded "VIF >= 10"
    }
```

---

## 6. 시나리오·시뮬레이션 (Phase 2)

```mermaid
erDiagram
    scenario_runs ||--o{ scenario_inputs : ""
    scenario_runs ||--o{ scenario_results : ""
    sgg_master ||--o{ scenario_results : ""
    variable_catalog ||--o{ scenario_inputs : ""
    model_registry ||--o{ scenario_runs : ""

    scenario_runs {
        int scenario_id PK
        varchar session_id
        varchar preset_name "newtown industrial green..."
        varchar model_id FK
        timestamp created_at
    }
    scenario_inputs {
        int scenario_id PK_FK
        varchar var_id PK_FK
        double delta_value "변수 변화량 Δ"
        double delta_pct
    }
    scenario_results {
        int scenario_id PK_FK
        varchar sgg_code PK_FK
        int year PK
        double pm25_bau
        double pm25_scenario
        double delta_pm25 "ΔPM2.5 지도 원천"
    }
```

---

## 7. 운영·품질 모니터링

```mermaid
erDiagram
    variable_catalog ||--o{ coverage_report : ""
    source_catalog ||--o{ api_call_log : ""

    coverage_report {
        int report_id PK
        varchar var_id FK
        int year
        int sgg_observed
        int sgg_interpolated
        int sgg_missing
        double coverage_rate "KPI 90 percent 이상"
    }
    api_call_log {
        int log_id PK
        varchar source_id FK
        timestamp called_at
        int http_status
        int retry_count
    }
```

---

## 8. 데이터 흐름 요약

```mermaid
sequenceDiagram
    participant Src as 외부 출처
    participant Raw as Layer 1<br/>Raw
    participant Long as Layer 2<br/>var_panel_long
    participant Wide as Layer 3<br/>panel_wide_view
    participant Model as 모델 학습
    participant Sim as 시뮬레이션

    Src->>Raw: fetcher (출처별 원천 보존)
    Raw->>Long: 집계·보간·매핑<br/>(메타플래그 부여)
    Long->>Wide: DuckDB PIVOT VIEW<br/>(저장 안 함)
    Wide->>Model: OLS·PanelOLS·XGB·Prophet·Stacking
    Model->>Sim: β계수 + BAU 예측
    Sim->>Sim: ΔPM2.5 = Σ(Δvar × β)
```
