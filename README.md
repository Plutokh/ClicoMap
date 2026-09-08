# 🌫️ ClicoMap

> **Cli**mate + **Eco**logy + **Map** — 지역 정책을 미세먼지 변화 시나리오로

대한민국 시·군·구의 PM2.5를 관측·예측하고, **특정 시군구에 시행한 정책이 대상 지역과 주변 지역의
PM2.5를 어떻게 바꿀지** 시나리오로 보여 주는 인터랙티브 대시보드입니다.

1차 실제 모델의 정책 범위는 **무공해차 전환**과 **대형 사업장 배출저감**입니다. 정책의 대상·기간·집행강도를
기록하고, 배출 변화와 바람·거리 기반 공간 전파를 거쳐 시군구별 ΔPM2.5와 불확실성 범위를 제시합니다.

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

기존 PM2.5 대시보드는 관측치 표출에 머물거나, 정책이 전국에 동일하게 적용된다고 가정하는 경우가 많습니다.
ClicoMap은 정책이 실제로 시행되는 **시군구·기간·강도**를 입력으로 삼고, 대상 지역과 주변 지역을 함께
비교하는 의사결정 보조 도구를 지향합니다.

- **관측·예측 레이어** — AirKorea 관측치, 기상, 국외 유입, 지역 배출기반을 결합해 시군구 PM2.5의 기준선을 추정합니다.
- **지역 정책 시나리오 레이어** — 정책 → 배출·활동 변화 → 공간 전파를 분리해, 특정 시군구와 주변 시군구의 ΔPM2.5를 계산합니다.

| 구분 | 기존 PM2.5 대시보드 | ClicoMap |
|---|---|---|
| 핵심 기능 | 측정치 표출, 회고적 분석 | 시군구별 정책 시나리오 + 주변 지역 파급효과 |
| 공간 단위 | 측정소 단위 | 시·군·구 단위 (약 226개) |
| 시간성 | 일·월 단위 통계 | 일별 관측·기상 패널 + 월·연 정책 실적 |
| 시나리오 비교 | ❌ | ✅ 대상 시군구 / 주변 시군구 / 전국 평균 비교 |
| 정책 입력 | 일반 설명·전국 가정 | 정책 종류·대상·기간·실제 집행강도 |
| 결과 표기 | 단일 수치 | ΔPM2.5 + 직접효과·파급효과 + 불확실성 범위 |

---

## ✅ 현재 진행 상황 (2026-09-03 기준)

| 영역 | 상태 | 비고 |
|---|---|---|
| 와이어프레임·UX | 완료 | Historical / BAU / Scenario 3-모드 토글, scenario는 모달 기반 편집 |
| Streamlit 프로토타입 | 완료 (mock) | 250개 시군구 choropleth, 시계열, SHAP, 메타가중치, 모델 비교 패널 |
| DB schema 설계 | 완료 | 27 tables + 3 views, FK·CHECK 제약 검증 완료 |
| 카탈로그 적재 | 완료 | 15 sources + 29 variables, sgg_alias 6건 (행정구역 변경) |
| 학술 정직성 프로토콜 | 완료 | `expected_sign` NULL 정책 + 사후 충전 절차 (`docs/expected_sign_protocol.md`) |
| 실측 스냅샷 반영 | 부분 완료 | CAPSS 2023 전구체 4종, 인구·산림·산단 활동변수 스냅샷 |
| AirKorea·ERA5 일별 패널 | 미착수 | 2018~2025 확정 PM2.5·기상 자료 적재 필요 |
| 시군구 정책 이력 | 미착수 | 전기차 출고·사업장 배출저감의 대상·기간·실적 수집 필요 |
| 지역 정책·공간확산 시나리오 | 설계 확정 | 무공해차 전환 + 대형 사업장 배출저감부터 구현 |
| 실제 선형·공간 패널 모델 | 미착수 | 정책 이력과 관측 패널 확보 후 학습·검증 |
| XGBoost·Prophet·Stacking | 보류 | 기준선 예측 개선이 검증될 때만 추가 |
| 경제비용 엔진·LLM 파서 | 보류 | 1차 정책 모델의 검증 이후 재검토 |

과거 구현 경과: [docs/REPORT_2026-05-27.md](docs/REPORT_2026-05-27.md) · 단계별 산출물·수락 기준: [ImplementationPlan.md](ImplementationPlan.md)

---

## 🎯 다음 구현 계획 — 시군구별 지역 정책 모델

### 1차 목표와 범위

임의의 모든 정책에 정밀한 인과효과를 주장하지 않는다. 먼저 실제 집행량을 확보할 수 있는 두 정책만
대상으로, **정책 시나리오 추정치**를 제공한다.

| 정책군 | 정책 강도 | 배출·활동 변화 | 우선 이유 |
|---|---|---|---|
| 무공해차 전환 | 시군구별 전기승용·화물·승합 실제 출고 대수 / 전체 차량 수 | 도로이동 연소·NOx 배출원단위 감소 | 지자체별 공고·출고 실적을 수집 가능 |
| 대형 사업장 배출저감 | 대상 사업장·배출구, 방지시설, 실제 감축량 | NOx·SOx·먼지 등 점오염원 배출 감소 | TMS/CleanSYS로 배출 변화 확인 가능 |

건설 비산먼지·녹지 확대·차량 운행제한은 정책 집행 실적과 적절한 비교군을 충분히 확보한 뒤 확장한다.

### 자료 수집 체크리스트

| 자료 | 최소 기간·단위 | 사용자가 받을 방법 | 원본 저장 위치 |
|---|---|---|---|
| PM2.5 확정자료 + 측정소 제원 | 2018~2025, 측정소 시간·일별 | [AirKorea 최종확정자료](https://www.airkorea.or.kr/web/last_amb_hour_data)에서 연도별 다운로드. `-999`는 결측으로 처리 | `clicomap/data/raw/airkorea/` |
| 기상 | 2018~2025, 일별 | [ERA5 CDS](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels?tab=download) 또는 [Earth Engine 내보내기 스크립트](scripts/earth_engine/export_era5_sgg_daily.js)로 한국 시군구의 U/V 바람, 기온, 이슬점, 강수, 기압, PBLH 확보 | `clicomap/data/raw/weather/` |
| 지역·부문별 배출 | 2018~2023, 시군구·연별 | [CAPSS](https://capss.air.go.kr/main.do) 통합검색에서 NOx·SOx·NH3·VOC·PM2.5와 배출원 대분류를 연도별 다운로드 | `clicomap/data/raw/capss/` |
| 전기차 정책 실적 | 2018~2025, 시군구·차종·연별 | [무공해차 통합누리집](https://www.ev.or.kr/nportal/buySupprt/initSubsidyPaymentCheckAction.do)에서 Excel 다운로드. 공고·접수 대신 **실제 출고**를 정책 강도로 사용 | `clicomap/data/raw/policy/ev_subsidy_sgg_year.csv` |
| 차량 등록대수 | 2018~2025, 시군구·연료·차종별 | KOSIS/자동차등록현황보고에서 시군구·연료별 표 다운로드. 시도 단위 자료는 시군구에 임의 배분하지 않음 | `clicomap/data/raw/vehicle/` |
| 대형 사업장 배출 | 2018~2024, 사업장·배출구·오염물질·연별 | CleanSYS에서 연간 배출량을 내려받고, 사업장 주소·좌표를 함께 보관 | `clicomap/data/raw/industry/` |
| 정책 이력 근거 | 정책별 | 지자체 공고·예산서·결산서·성과보고서의 URL과 PDF를 기록 | `clicomap/data/raw/policy/` |

계정·API 키가 필요한 AirKorea 실시간 API와 ERA5 CDS API 키는 저장소나 채팅에 넣지 않고, 사용자의 로컬 환경 설정에만 보관한다.

정책 이력의 최소 형식은 아래와 같다. 예산만 기록하지 않고 실제 출고·설치·감축 실적을 `actual_output`에 기록한다.

```csv
policy_id,policy_type,sgg_code,start_date,end_date,intensity,unit,actual_output,source_url
ev_2024_001,ev_subsidy,44230,2024-01-01,2024-12-31,340,vehicles,287,https://...
ind_2023_001,industrial_control,44230,2023-07-01,2025-06-30,20,percent_nox_reduction,18.2,https://...
```

### 모델과 시나리오 흐름

```text
정책 종류 + 대상 시군구 + 기간 + 집행강도
                 ↓
정책별 배출·활동 변화량 (ΔE)
                 ↓
거리·인접성·풍향 기반 공간 가중치 (W)
                 ↓
대상 시군구 직접효과 + 주변 시군구 파급효과
                 ↓
지도·시계열의 ΔPM2.5 및 불확실성 범위
```

기준선은 시군구·날짜 고정효과를 둔 선형 패널 모델로 시작한다.

```text
PM(i,t) = 지역고정효과(i) + 날짜고정효과(t)
        + β·기상(i,t) + γ·지역배출(i,t)
        + θ·정책강도(i,t) + ρ·주변지역 배출변화(i,t) + 오차
```

`θ`는 대상 지역의 직접효과, `ρ`는 바람·거리로 가중된 주변 지역의 파급효과를 뜻한다. 전기차처럼 누적되는
정책에는 1~12개월 지연효과를 별도 추정한다. 정책 계수는 이벤트 스터디, 위약 시행일·대상지역, 시간·지역
홀드아웃 검증을 통과한 경우에만 화면에 사용한다.

### 구현 순서

담당 데이터·모델·UI 작업의 상세 순서와 완료 기준은 [ImplementationPlan.md](ImplementationPlan.md)를 따른다.

1. AirKorea·ERA5·CAPSS 원본을 정규화해 2018~2025 일별/월별 시군구 패널을 만든다.
2. 전기차·대형 사업장 정책 이력을 `정책 × 시군구 × 기간 × 실제 실적`으로 적재한다.
3. 대상·기간·강도를 입력하는 UI와 거리·풍향 기반 공간확산 엔진을 구현한다.
4. 고정효과 선형모델과 이벤트 스터디로 정책 계수를 학습하고, 직접·파급효과의 신뢰구간을 계산한다.
5. 단일 ΔPM2.5가 아니라 `낮음 / 기준 / 높음` 시나리오와 데이터 품질 경고를 지도에 표시한다.

---

## 📂 프로젝트 구조

```
ClicoMap/
├── README.md                            # 본 문서
├── ImplementationPlan.md                 # 실제 데이터·모델·UI 구현 계획과 수락 기준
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
[AirKorea 확정 PM] [ERA5 기상] [CAPSS 배출] [정책 실적·CleanSYS]
        │              │            │              │
        └──────────────┴────────────┴──────────────┘
                               ▼
             [일별/월별 시군구 관측 패널]
                               │
                               ▼
              [고정효과 기준선 PM2.5 모델]
                               │
             ┌─────────────────┴─────────────────┐
             ▼                                   ▼
 [정책: 대상·기간·실제 집행강도]          [거리·인접성·풍향 가중치 W]
             │                                   │
             └──────► [배출·활동 변화량 ΔE] ◄────┘
                               │
                               ▼
      [대상 지역 직접효과 + 주변 지역 파급효과 + 불확실성]
                               │
                               ▼
       [Streamlit: 지도 · 시계열 · 시군구 상세 · 데이터 경고]
```

**설계 원칙**: 관측 PM2.5의 기준선과 정책에 따른 변화량을 분리한다. 1차 정책 결과는 해석 가능한 고정효과 선형모델과 공간 가중치만으로 산출하고, XGBoost·Prophet·Stacking은 기준선 예측을 유의하게 개선한다는 검증 결과가 있을 때만 보조적으로 도입한다.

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

### 기준선 PM2.5 모델 (1차)

```text
PM(i,t) = α(i) + λ(t) + β·Weather(i,t) + γ·Emission(i,t)
        + δ·LRTT(t) + ε(i,t)
```

`α(i)`는 시군구마다 거의 변하지 않는 특성, `λ(t)`는 계절·전국적 충격을 통제하는 고정효과다. `Weather`에는 풍속·풍향·강수·기온·혼합고, `Emission`에는 CAPSS 전구체와 차량·사업장 활동변수를 넣는다. 국외 장거리 이동(LRTT)은 별도 통제변수로 두어 지역 정책의 효과와 섞이지 않게 한다.

### 지역 정책·공간확산 시나리오 (1차)

```text
정책별 배출변화:  ΔE(j,t) = 기준 배출(j,t) × 정책강도(j,t) × 감축계수

시군구 i의 PM 변화:
ΔPM(i,t) = θ·ΔE(i,t) + ρ·Σ[j ≠ i] W(i,j,t)·ΔE(j,t)
```

`θ`는 정책 대상 시군구의 직접효과, 두 번째 항은 인접성·거리·풍향으로 구성한 `W(i,j,t)`를 통한 파급효과다. 전기차 정책은 누적 등록대수와 1~12개월 지연효과를 포함하며, 대형 사업장은 물질별 실제 감축량을 우선 사용한다. 화면에는 점 추정치만이 아니라 계수·감축량·공간가중치의 불확실성을 반영한 범위를 표시한다.

---

## 🎓 학술적 기여

### 1. 도구·데이터 기여 — 지역 정책의 해상도와 검증 가능성

한국 PM2.5 정책평가 도구의 정점에는 GAINS-Korea(Woo et al. 2024, *Scientific Reports*)가 있습니다. CAMx 화학수송모델로 source-receptor 행렬을 구축하여 BAU·AQ·MFR 시나리오의 PM2.5 농도와 건강영향을 2030년까지 전망하는 정통 환경공학 도구입니다. 다만 (1) 17개 광역지자체 단위, (2) 연 단위 정태적 시나리오, (3) IIASA 계정이 필요한 폐쇄형 웹, (4) 사전 정의된 소수 시나리오라는 제약이 있습니다.

ClicoMap은 GAINS-Korea의 보완재로 자리잡습니다. 화학수송모델을 대체하지 않고, 실측 패널과 정책의 **실제 집행량**을 사용해 (1) 시·군·구 단위, (2) 정책의 대상·기간·강도, (3) 대상 지역과 이웃 지역의 분리된 효과, (4) 데이터 품질·불확실성 공개를 제공하는 보조 도구를 지향합니다. 따라서 결과는 정밀 화학수송모델의 확정적 예측이 아니라, 지역 의사결정을 위한 관측 기반 시나리오 추정치로 해석합니다.

### 2. 방법론적 기여 — 정책 직접효과와 공간 파급효과의 분리

정책효과는 단순히 정책을 시행한 시군구의 전후 평균 차이로 계산하지 않는다. 기상·국외 유입·지역 고정특성을 통제하고, 시군구별 정책 강도와 주변 지역의 가중 배출변화를 분리한 고정효과 패널 모델을 사용한다. 사전 추세(event study), 위약 시행일·위약 대상지역, 시간·공간 홀드아웃을 함께 제시한다.

1차 정책군은 전기차 전환과 대형 사업장 감축으로 제한한다. 둘 다 정책 여부가 아닌 실제 출고·배출 감축 실적을 강도로 사용하기 때문이다. 자료와 검증 설계가 갖춰지기 전에는 이를 인과효과라고 부르지 않고, 시나리오 범위와 가정을 결과와 함께 공개한다.

XGBoost·Prophet·Stacking은 정책계수를 대체하지 않는다. 향후 이들이 기준선 PM 예측을 고정효과 모델보다 개선하는 경우에만, 반사실적 기준선을 보정하는 보조모델로 평가한다.

---

## 🔁 Mock → 실데이터 교체 가이드

`utils/data_loader.py::is_using_real_data()`가 `clicomap/data/historical/pm25_sgg_2015_2024.parquet` 존재 여부로 자동 판정합니다. 실데이터 파일이 있으면 Mock 경고 배너가 사라집니다.

| 모듈 | Mock 위치 | 실데이터 교체 위치 | Phase |
|---|---|---|---|
| PM2.5·기상 패널 | `mock/variable_values.py` | `clicomap/data/historical/pm25_sgg_2015_2024.parquet` (← AirKorea·ERA5 정규화 결과) | 1차 |
| 기준선 PM 예측 | `mock/variable_values.py::generate_bau_prediction` | `bau_predictions` 테이블 | 1차 |
| 정책·공간 계수 | `mock/beta_coefficients.py::BETA_MOCK` | `panel_coefficients` 테이블 (고정효과·이벤트 스터디 결과) | 1차 |
| 정책 이력 | 없음 | `clicomap/data/raw/policy/` + 정책 테이블 | 1차 |
| 공간 가중치 | 없음 | 시군구 인접행렬·거리·풍향으로 생성한 가중치 테이블 | 1차 |
| SHAP·메타가중치 | `mock/model_outputs.py` | XGBoost·Stacking 검증 결과 | 후속 |
| 모델 검증지표 | `mock/model_outputs.py::generate_model_metrics` | `model_registry`·`validation_results` 테이블 | 1차 |

---

## 🛠️ 기술 스택

| 영역 | 도구 | 선택 사유 |
|---|---|---|
| 프로토타입 | `streamlit` 1.57+ | `@st.dialog` 모달, AI 연동 친화적 |
| 데이터 처리 | `pandas` `numpy` `geopandas` | 지리 plotting 내장 |
| API 호출 | `requests` `tenacity` | 에어코리아 API 안정성 |
| 캐싱 | `st.cache_data` `joblib.Memory` | 원본 다운로드·패널 변환 재사용 |
| 저장소 | `duckdb` + `parquet` | 로컬 분석·SQL·Pandas 변환 1줄 |
| 모델링 (1차) | `linearmodels` `statsmodels` | 시군구·날짜 고정효과, 이벤트 스터디, 지연효과 |
| 공간 계산 | `geopandas` `numpy` | 인접성·거리·풍향 기반 공간 가중치 |
| 모델링 (후속) | `xgboost` `prophet` `scikit-learn` | 기준선 예측 개선 여부 검증 |
| 시각화 | `plotly` (`choropleth_map` MapLibre 기반) | 토큰 불필요, Streamlit 호환 |

---

## 📦 데이터 출처

`DB/04_seed_source_catalog.sql`에 15개 출처가 등록되어 있습니다.

| 분류 | 데이터 | 출처 | 기간 |
|---|---|---|---|
| 측정 (기준선) | 측정소별 PM2.5 최종확정자료 | 에어코리아 최종확정자료 | 2018~2025 |
| 측정소 | 측정소 좌표 | 에어코리아 측정소 정보 API | 1회성 |
| 경계 | 시·도/시·군·구 GeoJSON | 국가공간정보포털 | 2024 |
| 인구 | 시·군·구 인구 (월별) | 행안부 주민등록, KOSIS | 2015~현재 |
| 정책 실적 | 무공해차 실제 출고·보조금 지급 | 무공해차 통합누리집·지자체 결산 | 2018~2025 |
| 정책변수 | 자동차 등록현황 (연료·차종별) | KOSIS | 2018~2025 |
| 정책변수 | 산업단지 면적 | 한국산업단지공단 (제399003호) | 2015~현재 |
| 정책변수 | 산림 면적 | 산림청 산림기본통계 | 5년 주기 (보간) |
| 정책변수 | 건설 착공면적 | 국토교통부 세움터 | 분기 → 연 집계 |
| 전구체 | NOx·SOx·NH3·VOC 배출량 | CAPSS (국가미세먼지정보센터) | 2-3년 lag |
| 점오염원 정책 | 대형 사업장·배출구별 실제 배출·감축량 | CleanSYS·사업장 환경정보 | 2018~2024 |
| 통제변수 | 풍속·강수·풍향·기온·습도·MSLP | 기상청 ASOS | 2018~2025 |
| 통제변수 | PBLH·풍속·풍향 | ECMWF ERA5 (Copernicus CDS) | 2018~2025 |
| 국외 유입 | 백령도 PM2.5 | 에어코리아 | 2015~현재 |
| 국외 유입 | 중국 5개 도시 PM2.5 | OpenAQ | 2015~현재 |
| 기준 | WHO Air Quality Guidelines (2021) | WHO | 5μg/m³ 권고치 |

---

## 📚 참고 문헌

| 문헌 | 활용 포인트 |
|---|---|
| WHO Air Quality Guidelines (2021) | 연평균 5μg/m³ 권고치 |
| KEI 「PM2.5 저감효과 분석 및 향후 관리정책 로드맵」 | 정책 시나리오 사례 |
| Jun & Gu (2023, *PLOS ONE*) | 공간패널 + LRTT 38.4% 기여 |
| 장경수·여준호 (2020, 환경정책) | 패널 분석 선례, 산업 변수 정당성 |
| Woo et al. (2024, *Scientific Reports*) | GAINS-Korea 정통 환경공학 도구 |
| 대기환경보전법·CleanSYS 공개자료 | 사업장 배출량·저감 실적의 확인 근거 |
| 무공해차 보조금 업무처리지침·지자체 결산 | 전기차 정책의 실제 집행량 확인 근거 |

---

## ⚠️ 방법론적 한계

투명성을 위해 한계를 명시합니다.

- **측정소 대표성** — 시·군·구당 1~3개 측정소로 시·군·구 내 공간 변동을 충분히 반영하지 못함. 측정소 마커로 위치 투명성을 제공합니다.
- **국외 유입(LRTT)** — Jun & Gu (2023)에 따르면 LRTT가 한국 PM2.5의 38.4%(전국)·41.3%(수도권) 기여. 본 모델은 중국 5개 도시 PM2.5 평균을 단일 변수로 통제하지만, 풍향·기단 형성 등 기상 동학을 직접 반영하지는 못합니다.
- **2차 생성 PM2.5** — PM2.5의 상당 부분은 NOx·SOx 등의 대기 화학반응 생성물. 본 모델은 화학적 메커니즘을 미반영합니다.
- **정책 선택 편의와 인과성** — 정책이 오염이 높은 곳에 집중될 수 있어, 단순 전후 비교는 편향된다. 이벤트 스터디·위약검정·비교군·사전추세 검증이 통과하기 전에는 “인과효과”가 아니라 시나리오 추정치로 제시한다.
- **공간 가중치의 근사** — 거리·인접성·풍향 가중치 `W`는 실제 대기화학·지형·배출고도를 완전하게 재현하지 못한다. 화학수송모델 결과와의 비교 검증이 필요하다.
- **정책 실적의 불완전성** — 보조금 공고·예산은 실제 출고나 운행을 뜻하지 않으며, CleanSYS도 전체 사업장을 포괄하지 않는다. 따라서 가능한 한 출고·지급·실제 배출량·감축량을 사용하고 결측률을 함께 표시한다.
- **CAPSS 시차와 활동변수 보간** — CAPSS는 공표 시차가 있고, 일부 차량·산업 활동변수는 연 단위다. 최신 예측에는 최신 활동지표와 불확실성 범위를 병기한다.
- **모델 외삽 위험** — 관측된 정책강도와 다른 큰 감축 시나리오는 선형계수의 적용 범위를 벗어날 수 있다. 화면에서 범위를 경고하고 낮음·기준·높음 세 시나리오만 제공한다.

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
