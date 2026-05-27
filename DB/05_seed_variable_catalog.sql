-- =====================================================================
-- ClicoMap variable_catalog 초기 데이터
-- =====================================================================
-- 실행: duckdb clicomap.duckdb < 05_seed_variable_catalog.sql
-- 전제: 04_seed_source_catalog.sql 실행 완료 (FK 의존)
-- 데이터 원천: DATA.md "2. 변수 종합 매트릭스" 섹션
--
-- 변수 구성:
--   - 종속변수    1개 (TGT)
--   - 기상         9개 (M1-M9)
--   - 전구체       5개 (C1-C5)
--   - 정책 통제   10개 (P1-P10)
--   - 국외 유입    4개 (L1-L4)
--   - 합계        29개
--
-- expected_sign 정책 (학술 정직성 우선 — 사용자 결정):
--   - 초기 적재 시 전부 NULL.
--   - 모델 학습 후 β계수 부호를 확인한 다음, 별도 절차로 선행연구 근거를
--     찾아 채운다 (docs/expected_sign_protocol.md 참조).
--   - 이렇게 함으로써 "선행연구 부호를 미리 박아두고 그걸 재현 → 검증 성공"
--     이라는 확증편향 risk 를 차단.
--   - PRD KPI "4개 P0 정책변수 중 3개 이상 부호 선행연구 일치" 평가는 학습 후 진행.
-- reference_doi 정책: 마찬가지로 초기 NULL. 학습 후 동시 갱신.
--
-- is_simulation_input 정책 (DATA.md 섹션 1):
--   - 종속변수 (TGT)         → FALSE
--   - 기상 (M1-M9)            → FALSE (자연 조건, 정책 통제 불가)
--   - 전구체 (C1-C5)          → TRUE  (산단·농축산 정책으로 통제)
--   - 정책 통제 (P1-P10)     → TRUE  (정책 직접 입력)
--   - 국외 유입 (L1-L4)       → FALSE (외부 요인)
--
-- tier 정책 (DATA.md 섹션 4):
--   - Tier 1 (Phase 1 필수): TGT, M1-M7, C1-C3, P1-P6, L1-L2
--   - Tier 2 (확장):         C4, M8, M9, P7, P8, P9
--   - Tier 3 (선택):         C5, P10, L3, L4
-- =====================================================================


-- ─────────────────────────────────────────────────────────────────
-- 종속변수 (Target)
-- ─────────────────────────────────────────────────────────────────
INSERT INTO variable_catalog VALUES
('TGT', 'PM2.5 농도', 'target', 'ug/m3', 'hourly', 'station',
 'airkorea', 1, NULL, NULL, FALSE,
 '한국환경공단 최종확정 측정자료. 시간 단위 raw → 연 평균으로 var_panel_long 적재.');


-- ─────────────────────────────────────────────────────────────────
-- 기상 변수 M1-M9 (PM2.5 단기 변동성의 핵심)
-- ─────────────────────────────────────────────────────────────────
INSERT INTO variable_catalog VALUES
('M1', '혼합고 PBLH', 'meteorology', 'm', 'hourly', 'grid',
 'era5', 1, NULL, NULL, FALSE,
 'Planetary Boundary Layer Height. 낮을수록 정체로 PM 농축. ERA5 0.25° 격자.'),

('M2', '풍속 10m', 'meteorology', 'm/s', 'hourly', 'station',
 'kma_asos', 1, NULL, NULL, FALSE,
 '낮으면 정체 PM↑, 높으면 LRTT 동반 가능. KMA ASOS 102개소 최근접 매핑.'),

('M3', '강수량', 'meteorology', 'mm', 'hourly', 'station',
 'kma_asos', 1, NULL, NULL, FALSE,
 '세정효과 (wet deposition) → PM↓. KMA ASOS.'),

('M4', '상대습도 RH', 'meteorology', '%', 'hourly', 'station',
 'kma_asos', 1, NULL, NULL, FALSE,
 'RH > 70% 시 2차 생성 가속 (수상화학반응). KMA ASOS.'),

('M5', '기온 2m', 'meteorology', 'degC', 'hourly', 'station',
 'kma_asos', 1, NULL, NULL, FALSE,
 '복잡: NO3- 휘발 (↑ → 농도↓) vs SO4 광화학 (↑ → 농도↑). KMA ASOS.'),

('M6', '평균 해면기압 MSLP', 'meteorology', 'hPa', 'hourly', 'station',
 'kma_asos', 1, NULL, NULL, FALSE,
 '고기압 정체 → PM↑. KMA ASOS.'),

('M7', '850hPa 자오풍속 V850', 'meteorology', 'm/s', 'hourly', 'grid',
 'era5', 1, NULL, NULL, FALSE,
 '북풍 성분 (음수) 강할수록 중국 유입↑. ERA5 격자. 부호 해석 시 주의.'),

('M8', '황사 발생일수', 'meteorology', 'days', 'daily', 'national',
 'kma_asos', 2, NULL, NULL, FALSE,
 '봄철 황사 시 PM↑. KMA 황사관측, 전국 단일 적용.'),

('M9', '환기지수 VC', 'meteorology', 'm2/s', 'hourly', 'sgg',
 'era5', 2, NULL, NULL, FALSE,
 'Ventilation Coefficient = PBLH × wind_speed. 파생변수 (M1 × M2).');


-- ─────────────────────────────────────────────────────────────────
-- 2차 생성 전구체 C1-C5 (PM2.5 50% 이상이 2차 생성)
-- ─────────────────────────────────────────────────────────────────
INSERT INTO variable_catalog VALUES
('C1', 'NOx 배출량', 'precursor', 'ton/yr', 'yearly', 'sgg',
 'capss', 1, NULL, NULL, TRUE,
 'NO + NO2 → 질산염 NO3- 생성. CAPSS 2-3년 시점 lag. 시뮬레이션 입력 (산단·교통 정책).'),

('C2', 'SOx 배출량', 'precursor', 'ton/yr', 'yearly', 'sgg',
 'capss', 1, NULL, NULL, TRUE,
 'SO2 → 황산염 SO4 생성. CAPSS lag. 시뮬레이션 입력.'),

('C3', 'NH3 배출량', 'precursor', 'ton/yr', 'yearly', 'sgg',
 'capss', 1, NULL, NULL, TRUE,
 '암모니아 → NH4NO3·(NH4)2SO4. 충청도 NH3 30%↓ → PM 1.2µg/m³↓ (3.6%) 선행연구. 축산 92%.'),

('C4', 'VOC 배출량', 'precursor', 'ton/yr', 'yearly', 'sgg',
 'capss', 2, NULL, NULL, TRUE,
 'Volatile Organic Compounds → SOA (Secondary Organic Aerosol) 생성.'),

('C5', 'NH3 측정농도', 'precursor', 'ug/m3', 'hourly', 'station',
 'niers', 3, NULL, NULL, FALSE,
 '검증용 보조 변수. 국립환경과학원 부분 데이터만 공개.');


-- ─────────────────────────────────────────────────────────────────
-- 정책 통제 변수 P1-P10 (시뮬레이션 핵심 입력)
-- ─────────────────────────────────────────────────────────────────
INSERT INTO variable_catalog VALUES
('P1', '인구밀도', 'policy', 'people/km2', 'monthly', 'sgg',
 'mois', 1, NULL, NULL, TRUE,
 '인구밀도 1%↑ → PM2.5 0.214%↑ (장경수·여준호 2020). 행안부 인구 ÷ KOSIS 면적.'),

('P2', '차량 등록대수', 'policy', 'count', 'monthly', 'sgg',
 'kosis', 1, NULL, NULL, TRUE,
 '자동차 배기 PM2.5 기여 19.5-25%. 경유차가 NOx 주요 배출원이므로 C1과 상관 가능 (VIF 진단 필수).'),

('P3', '산업단지 면적', 'policy', 'km2', 'quarterly', 'sgg',
 'kicox', 1, NULL, NULL, TRUE,
 '산업도시 30%+ PM 기여. 1331개 산단을 시군구로 매핑 후 집계 필요. C1·C2와 상관 가능.'),

('P4', '건설 착공면적', 'policy', 'm2', 'quarterly', 'sgg',
 'seumto', 1, NULL, NULL, TRUE,
 '비산먼지 (CAPSS 12번 분류). 분기 → 연 집계 필요.'),

('P5', '도로 면적', 'policy', 'km2', 'yearly', 'sgg',
 'kosis', 1, NULL, NULL, TRUE,
 '도로재비산 (CAPSS 12번). 고속/일반/국도별 기여 다르나 면적만 사용 (한계).'),

('P6', '산림·녹지 면적', 'policy', 'km2', '5yearly', 'sgg',
 'forest', 1, NULL, NULL, TRUE,
 '녹지피복 ↑ → PM↓. 산림청 5년 주기 → 선형 보간 (is_interpolated = TRUE 표시).'),

('P7', '축산 사육두수', 'policy', 'head', 'quarterly', 'sgg',
 'kosis', 2, NULL, NULL, TRUE,
 'NH3 92% 기여 (KEI 보고서). C3 (NH3 배출량)과 중복 위험 → 변수 선택 검토.'),

('P8', '논·밭 면적', 'policy', 'km2', 'yearly', 'sgg',
 'kosis', 2, NULL, NULL, TRUE,
 '농업 NH3 + 노천소각.'),

('P9', '지역에너지 소비', 'policy', 'TOE', 'yearly', 'sgg',
 'kosis', 2, NULL, NULL, TRUE,
 '비산업·제조업 연소 부문.'),

('P10', '항만 물동량/공항 인접도', 'policy', 'ton', 'monthly', 'sgg',
 'spidc', 3, NULL, NULL, TRUE,
 '선박·항공 배출 (CAPSS 8번). 항만/공항별 → 시군구 매핑 필요.');


-- ─────────────────────────────────────────────────────────────────
-- 국외 유입 L1-L4 (LRTT, 한국 PM2.5 의 38.4% 기여 — Jun & Gu 2023)
-- ─────────────────────────────────────────────────────────────────
INSERT INTO variable_catalog VALUES
('L1', '백령도 PM2.5', 'foreign', 'ug/m3', 'hourly', 'station',
 'airkorea', 1, NULL, NULL, FALSE,
 'LRTT 직접 지표. 한국 서해 최서단 측정소. L2와 다중공선성 (VIF 필수).'),

('L2', '중국 5도시 PM2.5', 'foreign', 'ug/m3', 'hourly', 'station',
 'openaq', 1, NULL, NULL, FALSE,
 '베이징·톈진·상하이·칭다오·지난 평균. LRTT 38.4% (전국), 41-52% (수도권).'),

('L3', 'HYSPLIT 역궤적 origin', 'foreign', 'category', 'hourly', 'national',
 'noaa_hysplit', 3, NULL, NULL, FALSE,
 '정량 LRTT 분리. 작업 강도 매우 높음.'),

('L4', '위성 AOD MODIS', 'foreign', 'unitless', 'daily', 'grid',
 'nasa_earthdata', 3, NULL, NULL, FALSE,
 'Aerosol Optical Depth. 광역 에어로졸 부하. Earthdata 가입 필요.');


-- =====================================================================
-- 검증 쿼리 (실행 후 수동 확인용 — 코멘트로 보존)
-- =====================================================================
-- SELECT COUNT(*) FROM variable_catalog;  -- 기대: 29
-- SELECT category, COUNT(*) FROM variable_catalog GROUP BY category ORDER BY category;
--   기대: foreign 4, meteorology 9, policy 10, precursor 5, target 1
-- SELECT tier, COUNT(*) FROM variable_catalog GROUP BY tier ORDER BY tier;
--   기대: 1=19, 2=6, 3=4
-- SELECT COUNT(*) FROM variable_catalog WHERE is_simulation_input = TRUE;
--   기대: 14 (전구체 4 + 정책 10, C5는 검증용이라 FALSE)
