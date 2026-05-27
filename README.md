# 🌫️ ClicoMap

> **Cli**mate + **Eco**nomy + **Map** — 미세먼지를 경제로, 정책을 시나리오로

전국 시·군·구의 **실시간 PM2.5 측정치를 경제적 영향(건강비용·의료비·생산성 손실)으로 즉각 환산**하고,
정부·지자체의 **정책 텍스트를 입력**하면 베이스라인(BAU) 대비 PM2.5 변화량과 경제비용 차이를
시·군·구 단위 지도로 비교 시각화하는 인터랙티브 대시보드입니다.

> ⚠️ **Prototype 단계** — 현재 Streamlit 앱은 시연용 mock 데이터로 동작합니다.
> 실데이터·실모델 파이프라인은 DB 스키마(`DB/`)로 설계 완료, 적재 진행 중입니다.

---

## 🚀 빠른 시작

```bash
# 1. 가상환경 (선택)
python -m venv .venv
.venv\Scripts\activate          # Windows PowerShell
# source .venv/bin/activate     # macOS/Linux

# 2. 의존성 설치
pip install -r clicomap/requirements.txt

# 3. 앱 실행
streamlit run clicomap/app.py
```

브라우저가 자동으로 열리며 `http://localhost:8501`에서 작동합니다.

DB 검증 스크립트를 돌리려면:

```bash
pip install duckdb pyyaml
$env:PYTHONIOENCODING="utf-8"   # Windows 콘솔 이모지 출력용
python DB/06_verify_catalogs.py # → clicomap.duckdb 생성 + 27 tables/3 views/15 sources/29 variables 검증
```

---

## 📌 프로젝트 개요

기존 PM2.5 분석은 회고적 통계 표출에 머물거나, 정책 시뮬레이션과 경제영향 환산이 분리되어 있었습니다.
ClicoMap은 두 영역을 단일 대시보드로 통합합니다.

- **실시간 가시화 레이어** — 에어코리아 OpenAPI의 시·군·구 단위 PM2.5를 KEI BenMAP 농도-반응 함수와 결합해, 전국의 건강·경제비용을 거의 실시간(3시간 단위)으로 표출합니다.
- **정책 시뮬레이션 레이어** — 사용자가 정책 텍스트나 슬라이더로 시나리오를 입력하면, 3중 Stacking 앙상블이 예측한 BAU와 비교해 ΔPM2.5와 Δ경제비용을 산출합니다.

| 구분 | 기존 PM2.5 대시보드 | ClicoMap |
|---|---|---|
| 핵심 기능 | 측정치 표출, 회고적 분석 | 실시간 경제비용 환산 + 정책 시나리오 시뮬레이션 |
| 공간 단위 | 측정소 단위 | 시·군·구 단위 (약 226개) |
| 시간성 | 일·월 단위 통계 | 3시간 단위 거의 실시간 |
| 시나리오 비교 | ❌ | ✅ BAU vs 정책 시나리오 시계열·지도 비교 |
| LLM 연동 | ❌ | ✅ 정책 텍스트 자동 파싱 + 자연어 질의응답 (Phase 2) |
| 시간 범위 | 최근 데이터 | 2015~현재 historical + 2030 BAU 예측 |

---

## ✅ 현재 진행 상황 (2026-05-27 기준)

| 영역 | 상태 | 비고 |
|---|---|---|
| 와이어프레임·UX | 완료 | Historical / BAU / Scenario 3-모드 토글, scenario는 모달 기반 편집 |
| Streamlit 프로토타입 | 완료 (mock) | 250개 시군구 choropleth, 시계열, SHAP, 메타가중치, 모델 비교 패널 |
| DB schema 설계 | 완료 | 27 tables + 3 views, FK·CHECK 제약 검증 완료 |
| 카탈로그 적재 | 완료 | 15 sources + 29 variables, sgg_alias 6건 (행정구역 변경) |
| 학술 정직성 프로토콜 | 완료 | `expected_sign` NULL 정책 + 사후 충전 절차 (`docs/expected_sign_protocol.md`) |
| 마스터 데이터 적재 | 진행 중 | sgg_master·station_master·asos_station_master·era5_grid_master |
| Tier 1 변수 fetcher (19개) | 미착수 | Phase 1 즉시 다음 단계 |
| 모델 학습 (PanelOLS·XGBoost·Prophet·Stacking) | 미착수 | Phase 2 |
| LLM 정책 텍스트 파서·자연어 질의 | 미착수 | Phase 2 후반 |
| 경제비용 엔진 (BenMAP) | 미착수 | Phase 2 |

자세한 진행 보고서: [docs/REPORT_2026-05-27.md](docs/REPORT_2026-05-27.md)

---

## 📂 프로젝트 구조

```
ClicoMap/
├── README.md                            # 본 문서
├── .gitignore
│
├── clicomap/                            # Streamlit 앱 (prototype)
│   ├── app.py                           # 진입점 (모든 섹션 통합)
│   ├── requirements.txt
│   ├── config/
│   │   └── thresholds.yaml              # WHO·한국 PM2.5 기준선
│   ├── data/
│   │   ├── static/sgg.geojson           # 시군구 250개 경계
│   │   └── historical/                  # ← Phase 1 적재 위치 (gitignored)
│   ├── dashboard/                       # UI 컴포넌트 7개
│   │   ├── header.py                    # 헤더 + Historical/BAU/Scenario 토글
│   │   ├── map_layer.py                 # Plotly choropleth + 클릭 이벤트
│   │   ├── sgg_panel.py                 # 시군구 시계열·변수 현황
│   │   ├── scenario_panel.py            # 정책 편집 모달 (@st.dialog)
│   │   ├── comparison_panel.py          # ΔPM2.5·SHAP·메타가중치
│   │   ├── model_comparison_panel.py    # 5모델 비교·검증 1·2·3
│   │   └── footer_limitations.py        # 한계·기여·Reference
│   ├── scenarios/
│   │   ├── presets.py                   # 5개 정책 프리셋
│   │   └── simulate.py                  # B = BAU + Σ(Δ×β) 엔진
│   ├── mock/                            # ⚠️ 시연용 placeholder (실데이터 확보 시 교체)
│   │   ├── sgg_list.py
│   │   ├── beta_coefficients.py
│   │   ├── variable_values.py
│   │   └── model_outputs.py
│   ├── utils/
│   │   ├── data_loader.py               # @st.cache_data 래핑 로더
│   │   ├── airkorea_api.py
│   │   └── build_historical.py
│   └── smoke_test.py
│
├── DB/                                  # 데이터 파이프라인 단일 진실 공급원
│   ├── README.md                        # schema 설계 의도·사용법
│   ├── schema.dbml                      # DBML 원본 (dbdiagram.io 렌더링용)
│   ├── schema_mermaid.md                # Mermaid ERD 7장
│   ├── 01_create_tables.sql             # 27 테이블 CREATE DDL
│   ├── 02_create_view.sql               # 3 VIEW (Wide PIVOT + 품질 추적)
│   ├── 04_seed_source_catalog.sql       # 15개 출처
│   ├── 05_seed_variable_catalog.sql     # 29개 변수
│   ├── 06_verify_catalogs.py            # ⭐ 카탈로그 적재 검증 (가장 자주 실행)
│   ├── 03_verify_schema.py              # Wide PIVOT·FK·CHECK end-to-end 검증
│   └── sgg_alias.yaml                   # 행정구역 변경 6건
│
└── docs/                                # 프로젝트 문서
    ├── expected_sign_protocol.md        # 학술 정직성 — expected_sign 사후 충전 절차
    └── REPORT_2026-05-27.md             # 진행 보고서
```

---

## 🏗️ 시스템 아키텍처

```
[에어코리아 OpenAPI]              [Historical 패널 데이터]
         │                               │
         ▼ (3시간 주기, 페이지 일괄조회)    ▼ (2015~현재)
  ┌──────────────┐              ┌──────────────────────────┐
  │ 측정소 → 시군구 │              │  패널 │ XGBoost │ Prophet │
  │   공간조인    │              └────────────┬─────────────┘
  └──────┬───────┘                            ▼
         ▼                          [메타모델: LinearRegression(+)]
  ┌──────────────┐                            │
  │ 시군구 PM2.5  │                            ▼
  └──────┬───────┘                       [BAU 예측]
         │                                    │
         ▼ × 인구 × BenMAP 계수              │ + Σ(Δ변수 × β_panel)
  ┌─────────────────┐                        ▼
  │  경제비용 엔진   │ ◀─────────────  [정책 시나리오 B]
  │ (조기사망/의료/  │
  │  생산성)         │
  └────────┬────────┘
           ▼
  ┌────────────────────────────────────────────────┐
  │           Streamlit 멀티페이지 대시보드         │
  │ 실시간 지도 │ 시군구 상세 │ 시나리오 │ 자연어 질의 │
  └────────────────────────────────────────────────┘
```

**설계 원칙**: 앙상블은 BAU 예측 정확도를 위해 사용하되, 정책 시뮬레이션은 패널 회귀 계수만 사용해 해석 가능성을 확보합니다. XGBoost·Prophet은 변수의 marginal effect를 깔끔하게 표현하지 못하기 때문입니다.

---

## 🗄️ 데이터 레이어 (3-Layer)

`DB/` 폴더의 schema는 fetcher → 모델 → 대시보드 사이의 단일 진실 공급원입니다.

```
Layer 1 (Raw, 시간/일 단위 보존)
   │  fetcher가 출처별 원천 그대로 적재. 불변 (append-only).
   │  raw_pm25_hourly · raw_asos_hourly · raw_era5_hourly · raw_lrtt_*
   ▼
Layer 2 (Long Tidy, single source of truth)
   │  var_panel_long (sgg × year × var_id × value + 메타플래그)
   │  새 변수 추가 = INSERT, ALTER TABLE 불필요
   ▼
Layer 3 (Wide Model View)
   │  panel_wide_view — DuckDB VIEW. 저장 안 함. 학습 직전 DataFrame 변환.
   ▼
모델·시나리오·검증 결과 (영구 저장)
   model_registry · panel_coefficients · meta_weights · validation_results
```

**메타플래그** — Layer 2의 각 행은 `is_interpolated` / `is_lagged_value` / `is_aggregated` / `source_id` / `quality_flag`를 함께 저장합니다. 모델 잔차 분석 시 "이 시군구 오차가 큰 이유 = 보간값 비율이 높아서" 같은 진단을 가능하게 하고, "본 결과의 X%는 보간된 값에 의존" 같은 한계 명시를 자동 생성합니다.

자세한 설계 의도·쿼리·사용 흐름: [DB/README.md](DB/README.md)

---

## 🔢 핵심 변수

**Phase 1 prototype** (현재 mock): 11개 변수 (`clicomap/mock/beta_coefficients.py`)

**DB schema** (Phase 1·2 전체 설계): 29개 변수 (`DB/05_seed_variable_catalog.sql`)

| 카테고리 | 변수 수 | Tier 1 | Tier 2 | Tier 3 |
|---|---|---|---|---|
| 종속변수 (PM2.5) | 1 | 1 | 0 | 0 |
| 기상 (M1-M9) | 9 | 7 | 2 | 0 |
| 2차 생성 전구체 (C1-C5) | 5 | 3 | 1 | 1 |
| 정책 통제 (P1-P10) | 10 | 6 | 3 | 1 |
| 국외 유입 (L1-L4) | 4 | 2 | 0 | 2 |
| **합계** | **29** | **19** | **6** | **4** |

Phase 1 학습 대상은 Tier 1의 19개 변수. 시뮬레이션 슬라이더 입력 가능 변수는 14개 (전구체 4 + 정책 10).

**정책 통제 가능 핵심 변수 예시**

| 변수 | PM2.5 방향 | 데이터 출처 | 학술 근거 |
|---|---|---|---|
| 인구 밀도 (P1) | ↑ → PM ↑ | 행안부 주민등록, KOSIS | 인구밀도 1%↑ → PM2.5 일증가율 0.214%↑ (장경수·여준호 2020) |
| 차량 등록대수 (P2) | ↑ → PM ↑ | KOSIS 자동차 등록현황 | 자동차 배기 PM2.5 기여 19.5–25% |
| 산업단지 면적 (P3) | ↑ → PM ↑ | 한국산업단지공단 | 산업도시 30%+ PM 기여 |
| 산림·녹지 면적 (P6) | ↑ → PM ↓ | 산림청 산림기본통계 | 녹지피복률 영향요인 |
| NOx 배출량 (C1) | ↑ → PM ↑ | CAPSS | 2차 NO₃⁻ 생성 |
| NH3 배출량 (C3) | ↑ → PM ↑ | CAPSS | 충청 NH3 30%↓ → PM 1.2µg/m³↓ |

> **expected_sign 정책**: 학습 후 선행연구 근거로 사후 충전 (확증편향 차단). 자세한 절차: [docs/expected_sign_protocol.md](docs/expected_sign_protocol.md)

---

## 🧮 계산 수식

### 경제비용 엔진 (Phase 2)

```
[순간 비용 — 헤더용]
  순간_시간당_비용 = Σ_시군구 (current_PM2.5 × 인구 × 시간당_노출비용_계수)

[누적 비용 — 시·군·구 카드용]
  연환산_비용 = (월평균_PM2.5 − WHO권고치) × 인구 × BenMAP_연계수
  → 조기사망 / 의료비 / 생산성 손실 3종 분리
```

### 시뮬레이션 엔진 (Phase 2)

```
BAU 예측 (앙상블)
  ŷ_meta = α₀ + α₁·ŷ_panel + α₂·ŷ_xgb + α₃·ŷ_prophet
                                  (메타: LinearRegression(positive=True))

정책 시나리오 (패널 β계수만 사용 → 해석 가능성 우선)
  B(시나리오) = BAU(앙상블) + Σ_k (Δ변수_k × β_k_panel)

Δ경제비용
  Δ경제비용 = (B(시나리오) − BAU) × 인구 × BenMAP_계수
```

---

## 🎓 학술적 기여

### 1. 도구·데이터 기여 — 해상도와 접근성

한국 PM2.5 정책평가 도구의 정점에는 GAINS-Korea(Woo et al. 2024, *Scientific Reports*)가 있습니다. CAMx 화학수송모델로 source-receptor 행렬을 구축하여 BAU·AQ·MFR 시나리오의 PM2.5 농도와 건강영향을 2030년까지 전망하는 정통 환경공학 도구입니다. 다만 (1) 17개 광역지자체 단위, (2) 연 단위 정태적 시나리오, (3) IIASA 계정이 필요한 폐쇄형 웹, (4) 사전 정의된 소수 시나리오라는 제약이 있습니다.

ClicoMap은 GAINS-Korea의 보완재로 자리잡습니다. 화학수송모델 대신 실측치를 직접 활용하는 trade-off를 통해 (1) 시·군·구 226개 단위로 13배 정밀도 향상, (2) 3시간 단위 거의 실시간 갱신, (3) 공개 Streamlit 인터페이스, (4) 정책 텍스트 LLM 파싱 + 자유 슬라이더 입력을 제공합니다. GAINS-Korea가 광역·연 단위 정통 정책평가의 표준이라면, ClicoMap은 시·군·구·실시간 단위에서 시민·지자체가 직접 접근 가능한 보조 도구를 지향합니다.

### 2. 방법론적 기여 — 이질적 패러다임의 stacking

PM2.5 stacking 앙상블 선행연구는 모두 머신러닝 모델끼리 결합해 왔습니다(예: LSTM+XGBoost+LightGBM, RF+XGBoost+SVR). 본 연구는 **계량경제학적 패널 회귀를 베이스 모델로 포함하는 stacking**을 시도합니다. 패널 회귀의 평균적 선형관계, XGBoost의 비선형 교호작용, Prophet의 시계열 추세·계절성 — 서로 다른 종류의 정보를 추출하는 세 패러다임을 메타모델(LinearRegression with positive weights)로 결합하여 BAU 예측 정확도를 추정합니다.

단, 본 연구의 stacking은 **BAU 출발선 추정 전용**이며 정책 시뮬레이션 자체는 패널 β계수만 사용합니다(해석 가능성 우선). 이 분업의 정당성과 정책평가 도구로서의 기여는 다음 두 검증을 통해 사후적으로 평가됩니다.

- **검증 1**: 시군구 패널 데이터에서 stacking이 패널 단독 대비 RMSE를 유의미하게 개선하는가
- **검증 2**: 메타모델 가중치가 시·군·구별로 의미 있게 다르게 학습되어, 어느 모델이 어느 시·군·구에서 더 적합한지를 정량화할 수 있는가
- **검증 3 (Phase 2)**: 시군구별 best 모델 매트릭스를 정량화 (사용자 입력에 따라 어느 모델이 호출되는지 자동 결정)

검증 결과가 부정적일 경우, stacking을 학술 기여가 아닌 BAU 예측 보조도구로 포지셔닝을 조정합니다.

---

## 🔁 Mock → 실데이터 교체 가이드

`utils/data_loader.py::is_using_real_data()`가 `clicomap/data/historical/pm25_sgg_2015_2024.parquet` 존재 여부로 자동 판정합니다. 실데이터 파일이 있으면 Mock 경고 배너가 사라집니다.

| 모듈 | Mock 위치 | 실데이터 교체 위치 | Phase |
|---|---|---|---|
| PM2.5 historical | `mock/variable_values.py` | `clicomap/data/historical/pm25_sgg_2015_2024.parquet` (← `var_panel_long` PIVOT 결과) | Phase 1 |
| BAU 예측 | `mock/variable_values.py::generate_bau_prediction` | `bau_predictions` 테이블 | Phase 2 |
| β 계수 | `mock/beta_coefficients.py::BETA_MOCK` | `panel_coefficients` 테이블 (PanelOLS dump) | Phase 1 |
| SHAP | `mock/model_outputs.py::generate_shap_values` | XGBoost + shap 라이브러리 출력 | Phase 2 |
| 메타가중치 | `mock/model_outputs.py::generate_meta_weights` | `meta_weights` 테이블 | Phase 2 |
| 모델 메트릭 | `mock/model_outputs.py::generate_model_metrics` | `model_registry` 테이블 | Phase 2 |

---

## 🛠️ 기술 스택

| 영역 | 도구 | 선택 사유 |
|---|---|---|
| 프로토타입 | `streamlit` 1.57+ | `@st.dialog` 모달, AI 연동 친화적 |
| 데이터 처리 | `pandas` `numpy` `geopandas` | 지리 plotting 내장 |
| API 호출 | `requests` `tenacity` | 에어코리아 API 안정성 |
| 캐싱 | `st.cache_data` `joblib.Memory` | API 트래픽 + Prophet 학습비용 |
| 저장소 | `duckdb` + `parquet` | 로컬 분석·SQL·Pandas 변환 1줄 |
| 모델링 (베이스) | `linearmodels` `xgboost` `prophet` | 3중 앙상블 |
| 모델링 (메타) | `scikit-learn` (LinearRegression positive=True) | 가중치 해석 |
| 해석 | `shap` | XGBoost 변수 기여도 |
| 시각화 | `plotly` (`choropleth_map` MapLibre 기반) | 토큰 불필요, Streamlit 호환 |
| LLM (Phase 2) | Claude API | 정책 파싱·결과 해석 |
| 자연어 질의 (Phase 2) | PandasAI / LangChain Pandas Agent | 데이터프레임 대화 |

---

## 📦 데이터 출처

`DB/04_seed_source_catalog.sql`에 15개 출처가 등록되어 있습니다.

| 분류 | 데이터 | 출처 | 기간 |
|---|---|---|---|
| 측정 (실시간) | 측정소별 PM2.5 | 에어코리아 OpenAPI (`getMsrstnAcctoRltmMesureDnsty`) | 실시간 (3시간 주기) |
| 측정 (historical) | 최종확정 측정자료 | 한국환경공단 (공공데이터포털) | 2015~현재 |
| 측정소 | 측정소 좌표 | 에어코리아 측정소 정보 API | 1회성 |
| 경계 | 시·도/시·군·구 GeoJSON | 국가공간정보포털 | 2024 |
| 인구 | 시·군·구 인구 (월별) | 행안부 주민등록, KOSIS | 2015~현재 |
| 정책변수 | 자동차 등록현황 | KOSIS | 2015~현재 |
| 정책변수 | 산업단지 면적 | 한국산업단지공단 (제399003호) | 2015~현재 |
| 정책변수 | 산림 면적 | 산림청 산림기본통계 | 5년 주기 (보간) |
| 정책변수 | 건설 착공면적 | 국토교통부 세움터 | 분기 → 연 집계 |
| 전구체 | NOx·SOx·NH3·VOC 배출량 | CAPSS (국가미세먼지정보센터) | 2-3년 lag |
| 통제변수 | 풍속·강수·풍향·기온·습도·MSLP | 기상청 ASOS | 2015~현재 |
| 통제변수 | PBLH·850hPa V풍속 | ECMWF ERA5 (Copernicus CDS) | 2015~현재 |
| 국외 유입 | 백령도 PM2.5 | 에어코리아 | 2015~현재 |
| 국외 유입 | 중국 5개 도시 PM2.5 | OpenAQ | 2015~현재 |
| 환산 | 농도-반응 함수 계수 | KEI BenMAP 보고서 | — |
| 기준 | WHO Air Quality Guidelines (2021) | WHO | 5μg/m³ 권고치 |

---

## 📚 참고 문헌

| 문헌 | 활용 포인트 |
|---|---|
| WHO Air Quality Guidelines (2021) | 연평균 5μg/m³ 권고치 |
| KEI 「초미세먼지(PM2.5) 건강영향 평가 및 관리정책연구」 | BenMAP 건강편익 환산 |
| KEI 「PM2.5 저감효과 분석 및 향후 관리정책 로드맵」 | 정책 시나리오 사례 |
| Jun & Gu (2023, *PLOS ONE*) | 공간패널 + LRTT 38.4% 기여 |
| 장경수·여준호 (2020, 환경정책) | 패널 분석 선례, 산업 변수 정당성 |
| Son & Kim (2021, *Korean J. Remote Sensing*) | RF 기반 시·군·구 시각화 → 본 연구는 XGBoost로 강화 |
| Woo et al. (2024, *Scientific Reports*) | GAINS-Korea 정통 환경공학 도구 |
| Wolpert (1992) "Stacked Generalization" | 메타 학습 원전 |
| Taylor & Letham (2018) "Forecasting at Scale" | Prophet 원전 |
| 서울연구원 「2017 미세먼지 비상저감조치 효과분석」 | 차량 2부제 외부 계수 |

---

## ⚠️ 방법론적 한계

투명성을 위해 한계를 명시합니다.

- **시간당 비용의 학술 근거 약함** — BenMAP 연환산 함수를 시간 단위로 단순 분할하여 농도-반응 비선형성을 무시. 보조 지표로만 활용하며, 주력 지표는 누적 비용입니다.
- **측정소 대표성** — 시·군·구당 1~3개 측정소로 시·군·구 내 공간 변동을 충분히 반영하지 못함. 측정소 마커로 위치 투명성을 제공합니다.
- **인구 노출 가정** — 시·군·구 인구가 측정소 위치에 균등 노출된다고 가정. 실제로는 출퇴근·실내체류 차이가 존재합니다.
- **BenMAP 계수 이식** — BenMAP은 미국 EPA 도구를 한국에 이식한 것으로, 일부 농도-반응 함수는 미국 함수를 차용했습니다.
- **국외 유입(LRTT)** — Jun & Gu (2023)에 따르면 LRTT가 한국 PM2.5의 38.4%(전국)·41.3%(수도권) 기여. 본 모델은 중국 5개 도시 PM2.5 평균을 단일 변수로 통제하지만, 풍향·기단 형성 등 기상 동학을 직접 반영하지는 못합니다.
- **2차 생성 PM2.5** — PM2.5의 상당 부분은 NOx·SOx 등의 대기 화학반응 생성물. 본 모델은 화학적 메커니즘을 미반영합니다.
- **인과 vs 상관** — 패널 회귀 기반 상관관계 추정. "정책 시뮬레이션"이라는 표현을 사용하며 "인과효과 추정"은 자제합니다.
- **앙상블의 정책 시뮬레이션 분리** — 앙상블은 BAU 예측 전용이며, 시나리오 시뮬레이션은 패널 β계수만 사용. 비선형성·시계열성은 시나리오 결과에 미반영되며, 이는 해석 가능성을 위한 trade-off입니다.
- **단기 정책 적합성** — 차량 2부제 등 단기 정책은 연 단위 패널에서 신호가 약하므로, 외부 문헌 계수(서울연구원 2017)를 차용합니다.
- **점오염원** — 화력발전소는 면적 단위 변수와 메커니즘이 다르므로 단순화 모델로 처리됨을 명시합니다.
- **Phase 1 의존도 데이터 보간** — 일부 변수는 5년·분기 주기 원천을 연 단위로 보간/집계합니다 (`is_interpolated`/`is_aggregated` 메타플래그로 추적). 발표 시 보간값 의존도를 함께 보고합니다.

---

## 🧭 정직성 원칙

가이드 §정직성 원칙을 3가지 레이어에서 강제합니다.

1. **UI 배너** — 헤더에 "Prototype — all model results are mock data" 명시 (실데이터 적재 시 자동 제거)
2. **코드 격리** — `mock/` 디렉토리 자체가 한눈에 띄도록 분리. 실데이터·실모델 결과는 별도 위치 적재
3. **DB 레벨** — `variable_catalog.expected_sign`은 학습 전 NULL 강제 (확증편향 차단), [docs/expected_sign_protocol.md](docs/expected_sign_protocol.md) 절차로 사후 충전

`06_verify_catalogs.py`에서 `non_null_expected_sign = 0` 단언으로 코드 레벨에서 강제됩니다.

---

## 📄 라이선스

연구·교육 목적 사용은 자유롭게 가능합니다. 사용 시 출처(레포지토리 링크) 표기 부탁드립니다.

본 프로젝트는 2026 사회적 혁신 실험 III·IV 강의의 일환으로 진행 중입니다.
