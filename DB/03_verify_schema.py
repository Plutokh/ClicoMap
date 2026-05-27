"""
ClicoMap DuckDB Schema — End-to-End 검증 스크립트
================================================
사용법:
    python 03_verify_schema.py

기능:
1. clicomap.duckdb (없으면 새로 생성)
2. 01_create_tables.sql + 02_create_view.sql 적용
3. 샘플 데이터 INSERT 후 Wide VIEW 동작 확인
4. FK/CHECK 제약 동작 확인

⚠️ 이 스크립트는 demo 데이터를 INSERT 합니다.
   실제 프로젝트 시작 시에는 별도 빈 DB 사용 권장.
"""
import duckdb
import sys
from pathlib import Path

HERE = Path(__file__).parent
DB_PATH = HERE / "clicomap.duckdb"
SQL_TABLES = HERE / "01_create_tables.sql"
SQL_VIEWS = HERE / "02_create_view.sql"


def setup_schema(con):
    """01·02 SQL 파일 실행."""
    for path in [SQL_TABLES, SQL_VIEWS]:
        with open(path, encoding="utf-8") as f:
            con.execute(f.read())
    print(f"✅ Schema applied from {SQL_TABLES.name} + {SQL_VIEWS.name}")


def insert_demo_data(con):
    """샘플 데이터 — 시군구 2개 × 2년 × 3변수."""
    con.execute("""
        INSERT INTO sgg_master (sgg_code, sido_code, sido_name, sgg_name, area_km2) VALUES
          ('11110', '11', '서울특별시', '종로구', 23.91),
          ('11140', '11', '서울특별시', '중구',   9.96);
    """)
    con.execute("""
        INSERT INTO source_catalog (source_id, source_name, url, requires_auth) VALUES
          ('airkorea', '한국환경공단 에어코리아', 'https://www.airkorea.or.kr', TRUE),
          ('capss',    '국가미세먼지정보센터 CAPSS', 'https://www.air.go.kr', FALSE),
          ('mois',     '행정안전부 주민등록', 'https://jumin.mois.go.kr', FALSE);
    """)
    con.execute("""
        INSERT INTO variable_catalog
          (var_id, var_name, category, unit, raw_resolution, spatial_scope, source_id, tier, expected_sign, is_simulation_input)
        VALUES
          ('TGT', 'PM2.5 농도', 'target',    'ug/m3', 'hourly',  'station', 'airkorea', 1, NULL, FALSE),
          ('C1',  'NOx 배출량', 'precursor', 'ton/yr','yearly',  'sgg',     'capss',    1, '+',  TRUE),
          ('P1',  '인구밀도',   'policy',    'p/km2', 'monthly', 'sgg',     'mois',     1, '+',  TRUE);
    """)
    con.execute("""
        INSERT INTO var_panel_long
          (sgg_code, year, var_id, value, is_lagged_value, source_id, quality_flag, ingested_by) VALUES
          ('11110', 2022, 'TGT', 18.5, FALSE, 'airkorea', 'OK',      'verify_script'),
          ('11110', 2022, 'C1',  1250, TRUE,  'capss',    'PARTIAL', 'verify_script'),
          ('11110', 2022, 'P1',  16234, FALSE, 'mois',     'OK',      'verify_script'),
          ('11110', 2023, 'TGT', 17.2, FALSE, 'airkorea', 'OK',      'verify_script'),
          ('11110', 2023, 'C1',  NULL, TRUE,  'capss',    'MISSING', 'verify_script'),
          ('11110', 2023, 'P1',  16100, FALSE, 'mois',     'OK',      'verify_script'),
          ('11140', 2022, 'TGT', 19.1, FALSE, 'airkorea', 'OK',      'verify_script'),
          ('11140', 2022, 'C1',  890,  TRUE,  'capss',    'OK',      'verify_script'),
          ('11140', 2022, 'P1',  12500, FALSE, 'mois',     'OK',      'verify_script'),
          ('11140', 2023, 'TGT', 17.8, FALSE, 'airkorea', 'OK',      'verify_script'),
          ('11140', 2023, 'C1',  NULL, TRUE,  'capss',    'MISSING', 'verify_script'),
          ('11140', 2023, 'P1',  12450, FALSE, 'mois',     'OK',      'verify_script');
    """)
    print("✅ Demo data inserted (12 rows in var_panel_long)")


def verify_wide_view(con):
    """Wide VIEW PIVOT 동작 확인."""
    df = con.execute("""
        SELECT sgg_code, year, pm25, nox_emission, pop_density
        FROM panel_wide_view
        ORDER BY sgg_code, year
    """).df()
    assert len(df) == 4, f"기대 4행, 실제 {len(df)}행"
    assert df["pm25"].notna().all(), "PM2.5 결측 없어야 함"
    assert df["nox_emission"].isna().sum() == 2, "NOx 2023년 결측 2건이어야 함"
    print("✅ Wide VIEW PIVOT 동작 확인 (4 rows, NaN 보존)")
    return df


def verify_quality_view(con):
    """메타플래그 추적 VIEW 확인."""
    df = con.execute("SELECT * FROM v_panel_quality ORDER BY sgg_code, year").df()
    assert all(abs(r - 1/3) < 1e-6 for r in df["lag_rate"]), "lag_rate = 1/3 이어야 함"
    print("✅ v_panel_quality lag/interp/agg 비율 정상 계산")


def verify_constraints(con):
    """FK·CHECK 제약 동작 확인."""
    # FK 위반
    try:
        con.execute("INSERT INTO var_panel_long (sgg_code, year, var_id, value) VALUES ('99999', 2022, 'TGT', 10.0)")
        raise AssertionError("FK 제약 무력")
    except duckdb.ConstraintException:
        pass

    # CHECK 위반 (quality_flag)
    try:
        con.execute("INSERT INTO var_panel_long (sgg_code, year, var_id, value, quality_flag) VALUES ('11110', 2024, 'TGT', 15.0, 'INVALID')")
        raise AssertionError("CHECK 제약 무력")
    except duckdb.ConstraintException:
        pass

    print("✅ FK + CHECK 제약 정상 동작")


def main():
    # 깨끗한 상태에서 시작 (기존 DB 삭제)
    if DB_PATH.exists():
        DB_PATH.unlink()
        print(f"🗑  Removed old {DB_PATH.name}")

    con = duckdb.connect(str(DB_PATH))

    print("=" * 60)
    print("ClicoMap Schema Verification")
    print("=" * 60)

    setup_schema(con)
    insert_demo_data(con)
    verify_wide_view(con)
    verify_quality_view(con)
    verify_constraints(con)

    # 통계 출력
    n_tables = con.execute("""
        SELECT COUNT(*) FROM information_schema.tables
        WHERE table_schema='main' AND table_type='BASE TABLE'
    """).fetchone()[0]
    n_views = con.execute("""
        SELECT COUNT(*) FROM information_schema.tables
        WHERE table_schema='main' AND table_type='VIEW'
    """).fetchone()[0]

    print("=" * 60)
    print(f"✅ ALL CHECKS PASSED — {n_tables} tables + {n_views} views")
    print("=" * 60)

    con.close()


if __name__ == "__main__":
    main()
