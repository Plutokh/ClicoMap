# ClicoMap DB Schema

> ClicoMap Phase 1·2 데이터 파이프라인의 단일 진실 공급원.
> DATA.md (변수 정의) + 본 schema (저장 구조) = 데이터 파이프라인 명세 완결.

## 빠른 안내 — "어떤 파일을 봐야 하나"

처음 폴더를 여시는 분, 또는 오랜만에 돌아온 분을 위한 길잡이.

### 🎯 목적별 가이드

| 하고 싶은 일 | 보시면 되는 파일 |
|---|---|
| Schema 모양 빠르게 보기 (그림) | `schema_mermaid.md` |
| Schema 전체 정의 정확히 보기 | `schema.dbml` (또는 dbdiagram.io 에 붙여넣기) |
| 왜 이렇게 설계했는지 알기 | `README.md` (본 문서, 이 표 아래 섹션들) |
| 교수님·동료에게 공유하기 | `schema_mermaid.md` + `README.md` |
| 내 컴퓨터에서 DB 만들기 | `06_verify_catalogs.py` 한 줄 실행 (`pip install duckdb pyyaml` 필요) |
| 학습 후 expected_sign 채우는 절차 | `docs/expected_sign_protocol.md` |

### 📁 전체 파일 목록 (11개)

**A. Schema 정의** — schema 가 어떻게 생겼는지 표현

| 파일 | 형태 | 내용 |
|---|---|---|
| `schema.dbml` | DBML 텍스트 (578 줄) | 21개 테이블 + VIEW 의 전체 컬럼·타입·관계 정의. dbdiagram.io 렌더링용. **schema 의 원본 진실 공급원.** |
| `schema_mermaid.md` | Mermaid ERD 7개 | 가독성 우선 그림 (마스터·Raw·Long·Wide·모델·시나리오·운영). GitHub·Notion 자동 렌더링. |
| `README.md` | 본 문서 | 설계 의도·핵심 결정 사항·사용법. |

**B. Schema 구현** — SQL 로 실제 DB 만들기

| 파일 | 역할 | 실행 시점 |
|---|---|---|
| `01_create_tables.sql` | 27 개 테이블 CREATE DDL | 최초 1회 |
| `02_create_view.sql` | 3 개 VIEW (panel_wide_view + 메타 추적 2개) | 01 이후 |

**C. 카탈로그 적재** — 마스터 메타데이터 채우기

| 파일 | 역할 | 행 수 |
|---|---|---|
| `04_seed_source_catalog.sql` | 데이터 출처 카탈로그 | 15 |
| `05_seed_variable_catalog.sql` | 변수 카탈로그 (expected_sign 은 NULL, 학습 후 채움) | 29 |
| `sgg_alias.yaml` | 행정구역 변경 통일 매핑 (DB 적재는 sgg_master 적재 후) | 6 |

**D. 검증 스크립트** — 모든 게 잘 동작하는지 확인

| 파일 | 역할 |
|---|---|
| `03_verify_schema.py` | Schema 동작 검증 (sample 데이터로 Wide PIVOT + FK + CHECK 제약 테스트) |
| `06_verify_catalogs.py` | **카탈로그 적재 검증 (가장 자주 쓸 스크립트).** Schema + 카탈로그 + yaml 구조까지 한번에 점검. |

**E. 문서**

| 파일 | 역할 |
|---|---|
| `docs/expected_sign_protocol.md` | 학습 후 expected_sign 채우는 3 단계 절차. 확증편향 차단 정직성 보장 장치. |

### ▶️ 가장 빠른 시작 방법

```bash
pip install duckdb pyyaml
python 06_verify_catalogs.py
# → clicomap.duckdb 파일 생성 + 모든 검증 통과 메시지
```

3 초 안에 27 tables + 3 views + 15 sources + 29 variables 가 모두 적재된 DB 파일이 생깁니다.

---

## 핵심 설계 결정 (요약)

### 1. Storage: DuckDB + Parquet

| 결정 | 채택 | 포기 | 사유 |
|---|---|---|---|
| RDBMS 대신 DuckDB | 로컬 분석 + SQL + Pandas 변환 1줄 | 동시 다중 사용자 | 학교 prototype, Streamlit 단일 인스턴스 |
| Parquet 영구 저장 | 압축률·컬럼 지향 읽기 | 즉시 편집성 | Layer 1·2 는 append-only 성격 |
| Layer 3 는 VIEW | single source of truth 보존 | 사전 계산 캐시 | `var_panel_long` 갱신 시 자동 반영 |

### 2. 3-Layer 구조

```
Layer 1 (Raw, 시간/일 단위 보존)
   │  fetcher 가 출처별 원천 그대로 적재. 불변 (append-only).
   ▼
Layer 2 (Long Tidy, single source of truth)
   │  sgg × year × var_id × value + 메타플래그
   │  새 변수 추가 = INSERT, ALTER TABLE 불필요
   ▼
Layer 3 (Wide Model View)
   │  DuckDB VIEW. 저장 안 함. 학습 직전 DataFrame 변환.
   ▼
모델·시나리오·검증 결과 (영구 저장)
```

### 3. 메타플래그 (Layer 2 의 핵심)

`var_panel_long` 의 각 행마다 다음 플래그를 함께 저장한다.

| 플래그 | 의미 | 예시 |
|---|---|---|
| `is_interpolated` | 시간/공간 보간 여부 | 산림 5년 주기 → 연 보간 |
| `is_lagged_value` | 시점 lag 로 carry-forward | CAPSS 2024년 값에 2022년 데이터 |
| `is_aggregated` | 시간/분기 → 연 집계 여부 | 세움터 분기 → 연 합산 |
| `source_id` | 출처 카탈로그 FK | `capss`, `kosis`, `era5` |
| `source_file` | 원천 파일 경로 | 재현성 추적 |
| `quality_flag` | OK / PARTIAL / PROXY / MISSING | 검증·발표 보고용 |

**왜 중요한가**
- 모델 잔차 분석 시 "이 시군구의 오차가 큰 이유 = 보간값 비율이 높아서" 라는 식의 진단 가능
- 한계 명시 섹션 자동 생성: "본 결과의 X%는 보간된 값에 의존" 정직 보고
- 다중공선성 진단 시 source 단위 정렬로 더미 변수 회피

### 4. variable_catalog 단일 카탈로그

30개 변수의 **모든 메타정보**를 `variable_catalog` 한 테이블에 모은다.
- DATA.md ↔ DB schema 의 1:1 대응 자동 유지
- 시뮬레이션 슬라이더 UI 가 `is_simulation_input = TRUE` 조건으로 자동 생성됨
- Phase 1 → Phase 2 변수 확장 시 `tier` 컬럼만 갱신

---

## v1 → v2 schema 변경점

| 항목 | v1 (가정) | v2 (현재) |
|---|---|---|
| 변수 개수 | 4 정책변수 | 30개 (정책 10 + 기상 9 + 전구체 5 + 국외 4 + 종속 1 + 보조 1) |
| 메타플래그 | source 만 | interpolated / lagged / aggregated / quality 까지 |
| 모델 비교 | RMSE 하나 | 5개 모델 × 3개 지표 + 검증 가설 1·2·3 + VIF + Fallback |
| 시나리오 입력 | 단순 dict | scenario_runs / inputs / results 정규화 |
| Raw 보존 | 연 집계만 | 시간·일 단위 원천 영구 보존 (Phase 2 재활용) |
| economics 모듈 | 있음 | **완전 삭제** (교수님 피드백) |

---

## 사용 흐름

### 초기 셋업 (Phase 1 시작 전)

```bash
# 1. DuckDB 설치
pip install duckdb

# 2. 스키마 생성 (DBML → SQL 변환 또는 수동 작성)
# DBML 의 Table 정의를 DuckDB CREATE TABLE 로 옮긴다.
# Layer 3 panel_wide_view 는 CREATE VIEW 로 작성.

# 3. 마스터 테이블 적재 (전 변수 적재 전 필수)
#    - sgg_master (국가공간정보포털 GeoJSON 에서 추출)
#    - sgg_alias  (config/sgg_alias.yaml 에서 적재)
#    - variable_catalog (DATA.md 에서 자동 생성)
#    - source_catalog
```

### 변수 적재 (Tier 1 19개 → Tier 2 → Tier 3)

```python
# 각 fetcher 의 패턴
def ingest_capss_nox(year):
    df_raw = fetch_capss_file(year)              # 출처 원천
    df_sgg = map_to_sgg(df_raw)                  # sgg_code 통일
    df_long = to_long_format(df_sgg,
                             var_id="C1",
                             is_lagged_value=(year - df_raw.year_actual > 0),
                             source_id="capss",
                             source_file=df_raw.source_file,
                             quality_flag="OK")
    con.execute("INSERT INTO var_panel_long SELECT * FROM df_long")
```

### 모델 학습 직전

```python
import duckdb
con = duckdb.connect("clicomap.duckdb")

# Wide DataFrame 한 줄
df_wide = con.execute("SELECT * FROM panel_wide_view").df()

# PanelOLS 학습
from linearmodels import PanelOLS
model = PanelOLS.from_formula("pm25 ~ pop_density + nox_emission + ... + EntityEffects",
                              data=df_wide.set_index(["sgg_code", "year"]))
```

### VIF 진단 (변수 추가/제거 시마다)

```python
# var_panel_long 에서 직접 VIF 계산
df = con.execute("""
    SELECT sgg_code, year, var_id, value
    FROM var_panel_long
    WHERE var_id IN ('P1','P2','P3','C1','C2','C3')
""").df().pivot(index=["sgg_code","year"], columns="var_id", values="value")

# VIF 결과를 vif_diagnostics 에 적재
```

---

## 주요 쿼리 (개발 시 자주 쓸 것들)

```sql
-- 1. 변수별 결측률 (2022)
SELECT
  var_id,
  AVG(CASE WHEN value IS NULL THEN 1.0 ELSE 0 END) AS missing_rate
FROM var_panel_long
WHERE year = 2022
GROUP BY var_id
ORDER BY missing_rate DESC;

-- 2. 보간값 의존도가 높은 시군구
SELECT
  sgg_code,
  AVG(CAST(is_interpolated AS INT)) AS interp_rate
FROM var_panel_long
WHERE year = 2022
GROUP BY sgg_code
HAVING AVG(CAST(is_interpolated AS INT)) > 0.3;

-- 3. 5개 모델 RMSE 비교 (Section E)
SELECT
  model_name, phase, rmse, mae, r2
FROM model_registry
WHERE is_current = TRUE
ORDER BY phase, rmse;

-- 4. 시군구별 best 모델 (검증 3)
-- per-sgg test loss 가 필요한데, model_registry 만으로는 부족 →
-- 별도 sgg_level_metrics 테이블 추가 검토 (Phase 2 진입 시점에)

-- 5. 다중공선성 우려 변수 쌍
SELECT a.var_id, b.var_id, a.vif, b.vif
FROM vif_diagnostics a JOIN vif_diagnostics b ON a.diagnosis_id = b.diagnosis_id
WHERE a.var_id < b.var_id AND (a.vif >= 10 OR b.vif >= 10);
```

---

## 보류·검토 사항 (TODO)

다음은 schema 완성도를 더 높이려면 결정 필요한 부분. Phase 1 진행하면서 자연스럽게 답이 나올 것.

1. **시군구별 모델 성능 (Section E 검증 3)**
   현재 `model_registry` 는 전체 RMSE 만 저장. 시군구별 best 모델 매트릭스는 별도 `sgg_level_metrics(sgg_code, model_id, rmse)` 테이블 필요. Phase 2 진입 시 추가 검토.

2. **Tier 3 변수 (L3 HYSPLIT, L4 AOD)**
   현재 schema 에 컬럼만 잡혀있고 raw 테이블은 미정의. Phase 2 후반에 데이터 확보 후 추가.

3. **Streamlit session_state 영구화**
   `scenario_runs` 가 사용자 시나리오를 저장하지만, Streamlit 재시작 시 session_id 가 달라짐. 재현성 필요하면 사용자 노트 + scenario_id 매핑 별도 저장 검토.

4. **panel_wide_view 의 동적 컬럼 처리**
   변수가 30 → 35 로 늘어나면 VIEW 정의도 수정해야 함. `variable_catalog` 기반 동적 PIVOT 함수 작성 검토.

---

## 진행 상황 (2026-05 현재)

### ✅ 완료
- [x] Schema 설계 (DBML + Mermaid + README)
- [x] DuckDB DDL 변환 + 검증 (27 tables + 3 views, 동작 확인됨)
- [x] `source_catalog` 적재 (15개 출처)
- [x] `variable_catalog` 적재 (29개 변수, expected_sign 은 NULL 정책)
- [x] `sgg_alias.yaml` 작성 (6건 행정구역 변경, DB 적재는 sgg_master 후)
- [x] `docs/expected_sign_protocol.md` 학습 후 채우기 절차 정의

### ⬜ 남은 마스터 테이블
- [ ] `sgg_master` — 시군구 226개 (국가공간정보포털 GeoJSON 필요)
- [ ] `station_master` — PM2.5 측정소 (에어코리아 측정소 정보 + 공간조인)
- [ ] `asos_station_master` — ASOS 102개소 (KMA)
- [ ] `era5_grid_master` — 한국 영토 격자 ~80개 (ERA5)
- [ ] `sgg_alias` DB 적재 (sgg_master 의존)

### ⬜ Tier 1 변수 데이터 적재 (19개)
- [ ] TGT (PM2.5), M1-M7, C1-C3, P1-P6, L1-L2
- 각 변수마다: fetcher → cleaner → sgg_mapper → var_panel_long 적재

### ⬜ 모델링·시각화 (Phase 1)
- [ ] VIF 진단
- [ ] OLS baseline + PanelOLS
- [ ] Streamlit 헬로월드 + 지도·시계열·시군구 패널

---

## 다음 단계 권장 순서

권장 순서는 두 가지 패턴 중 선택 가능:

**패턴 A (정공법)** — 마스터부터 모두 완성 후 fetcher 시작
1. `sgg_master` 적재 (GeoJSON 다운로드 + GeoPandas centroid 추출)
2. `station_master` + `asos_station_master` + `era5_grid_master` 적재
3. Tier 1 fetcher 19개 작성

**패턴 B (vertical slice)** — 가장 쉬운 변수 1개로 end-to-end 관통
1. `sgg_master` 최소 적재 (시군구 코드·이름만, 좌표는 나중)
2. P1(인구) fetcher 만 작성 → var_panel_long 적재
3. OLS 1변수 학습 → 작동 확인 → 나머지 변수 확장

선택 기준: 시간이 빠듯하고 빠른 시범 결과물이 필요하면 B, 차분히 정공법이면 A.
