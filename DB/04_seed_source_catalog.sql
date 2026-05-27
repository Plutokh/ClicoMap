-- =====================================================================
-- ClicoMap source_catalog 초기 데이터
-- =====================================================================
-- 실행: duckdb clicomap.duckdb < 04_seed_source_catalog.sql
-- 전제: 01_create_tables.sql 실행 완료
-- 데이터 원천: DATA.md "3. 데이터 출처 접근 방법" 섹션
--
-- 13개 출처 등록:
--   1. airkorea       — 한국환경공단·에어코리아 (TGT, L1)
--   2. capss          — 환경부 국가미세먼지정보센터 (C1-C4)
--   3. kma_asos       — 기상청 ASOS (M2-M6, M8)
--   4. era5           — ECMWF Copernicus CDS (M1, M7)
--   5. openaq         — OpenAQ 중국 PM2.5 (L2)
--   6. kosis          — 국가통계포털 (P2, P5, P7, P8, P9)
--   7. mois           — 행정안전부 주민등록 (P1)
--   8. kicox          — 한국산업단지공단 (P3)
--   9. seumto         — 국토교통부 세움터 (P4)
--  10. forest         — 산림청 임업통계 (P6)
--  11. spidc          — 해양수산부 SP-IDC (P10)
--  12. niers          — 국립환경과학원 (C5)
--  13. noaa_hysplit   — NOAA HYSPLIT (L3)
--  14. nasa_earthdata — NASA Earthdata (L4)
--  15. nsdi           — 국가공간정보포털 (GEO, 매핑용)
-- =====================================================================

INSERT INTO source_catalog
    (source_id, source_name, url, api_endpoint, requires_auth, rate_limit, license, contact)
VALUES
    ('airkorea',
     '한국환경공단 에어코리아',
     'https://www.airkorea.or.kr',
     'http://apis.data.go.kr/B552584/ArpltnInforInqireSvc',
     TRUE,
     'dev: 500/day, prod: 500000/day',
     '공공데이터 개방 (data.go.kr)',
     '공공데이터포털'),

    ('capss',
     '환경부 국가미세먼지정보센터 CAPSS',
     'https://www.air.go.kr',
     NULL,
     FALSE,
     'unlimited (파일 다운로드)',
     '공공데이터',
     '국가미세먼지정보센터'),

    ('kma_asos',
     '기상청 ASOS 기상자료개방포털',
     'https://data.kma.go.kr',
     'http://apis.data.go.kr/1360000/AsosHourlyInfoService',
     TRUE,
     '10000/day (API)',
     '공공데이터 개방',
     '기상청'),

    ('era5',
     'ECMWF Copernicus Climate Data Store',
     'https://cds.climate.copernicus.eu',
     'cdsapi (Python lib)',
     TRUE,
     'unlimited (큐 대기)',
     'Copernicus Licence',
     'ECMWF'),

    ('openaq',
     'OpenAQ Global Air Quality',
     'https://explore.openaq.org',
     'https://api.openaq.org/v3',
     TRUE,
     '10000/day',
     'CC BY 4.0',
     'OpenAQ'),

    ('kosis',
     '국가통계포털 KOSIS',
     'https://kosis.kr',
     'https://kosis.kr/openapi',
     TRUE,
     '10000/day (API)',
     '공공누리 4유형',
     '통계청'),

    ('mois',
     '행정안전부 주민등록 인구통계',
     'https://jumin.mois.go.kr',
     NULL,
     FALSE,
     'unlimited (파일)',
     '공공누리 4유형',
     '행정안전부'),

    ('kicox',
     '한국산업단지공단',
     'https://www.kicox.or.kr',
     NULL,
     FALSE,
     'unlimited (파일)',
     '공공데이터',
     '한국산업단지공단'),

    ('seumto',
     '국토교통부 건축행정시스템 세움터',
     'https://cloud.eais.go.kr',
     NULL,
     FALSE,
     'unlimited (사이트)',
     '공공데이터',
     '국토교통부'),

    ('forest',
     '산림청 임업통계',
     'https://www.forest.go.kr',
     NULL,
     FALSE,
     'unlimited (PDF/Excel)',
     '공공데이터',
     '산림청'),

    ('spidc',
     '해양수산부 항만운영정보시스템 SP-IDC',
     'https://new.spidc.go.kr',
     NULL,
     FALSE,
     'unlimited',
     '공공데이터',
     '해양수산부'),

    ('niers',
     '국립환경과학원',
     'https://www.nier.go.kr',
     NULL,
     FALSE,
     '부분 데이터만 공개',
     '공공데이터',
     '국립환경과학원'),

    ('noaa_hysplit',
     'NOAA HYSPLIT 역궤적 모델',
     'https://www.ready.noaa.gov/HYSPLIT.php',
     NULL,
     FALSE,
     '웹 사례별',
     'US Public Domain',
     'NOAA Air Resources Lab'),

    ('nasa_earthdata',
     'NASA Earthdata (MODIS AOD)',
     'https://earthdata.nasa.gov',
     'Earthdata Login API',
     TRUE,
     'unlimited',
     'NASA Open Data',
     'NASA Earthdata'),

    ('nsdi',
     '국가공간정보포털 (행정경계 GeoJSON)',
     'https://www.nsdi.go.kr',
     NULL,
     FALSE,
     'unlimited',
     '공공데이터',
     '국토교통부 / LX');

-- 검증: 15개 행 INSERT 확인
-- SELECT COUNT(*) FROM source_catalog;  -- 기대: 15
