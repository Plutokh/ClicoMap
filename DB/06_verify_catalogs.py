"""
ClicoMap 세션 1 검증 — Catalog Seed
====================================
사용법:
    python 06_verify_catalogs.py

기능:
1. 깨끗한 DB 재생성
2. Schema + Catalog 적재
3. 카운트·카테고리 분포·FK 정합성 검증
4. sgg_alias.yaml 구조 검증 (DB 적재는 sgg_master 후로 미룸)

필요:
    pip install duckdb pyyaml
"""
import duckdb
import yaml
import sys
from pathlib import Path

HERE = Path(__file__).parent
DB_PATH = HERE / "clicomap.duckdb"

EXPECTED = {
    "tables": 27,
    "views": 3,
    "sources": 15,
    "variables": 29,
    "tier1": 19,
    "tier2": 6,
    "tier3": 4,
    "simulation_inputs": 14,
    # 학습 전에는 모든 expected_sign 이 NULL 이어야 함 (확증편향 차단 정책).
    # 학습 후 docs/expected_sign_protocol.md 의 절차로 채운다.
    "non_null_expected_sign": 0,
}


def run():
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = duckdb.connect(str(DB_PATH))

    # 1) Schema
    for f in ["01_create_tables.sql", "02_create_view.sql"]:
        con.execute((HERE / f).read_text(encoding="utf-8"))

    # 2) Catalogs
    con.execute((HERE / "04_seed_source_catalog.sql").read_text(encoding="utf-8"))
    con.execute((HERE / "05_seed_variable_catalog.sql").read_text(encoding="utf-8"))

    # 3) 카운트 검증
    checks = {
        "sources":           con.execute("SELECT COUNT(*) FROM source_catalog").fetchone()[0],
        "variables":         con.execute("SELECT COUNT(*) FROM variable_catalog").fetchone()[0],
        "tier1":             con.execute("SELECT COUNT(*) FROM variable_catalog WHERE tier=1").fetchone()[0],
        "tier2":             con.execute("SELECT COUNT(*) FROM variable_catalog WHERE tier=2").fetchone()[0],
        "tier3":             con.execute("SELECT COUNT(*) FROM variable_catalog WHERE tier=3").fetchone()[0],
        "simulation_inputs": con.execute("SELECT COUNT(*) FROM variable_catalog WHERE is_simulation_input").fetchone()[0],
        # 학습 전 단계: expected_sign 이 채워진 변수가 있으면 안 됨.
        # 학습 후 docs/expected_sign_protocol.md 절차로 채우면 이 assert 는 갱신 필요.
        "non_null_expected_sign": con.execute(
            "SELECT COUNT(*) FROM variable_catalog WHERE expected_sign IS NOT NULL"
        ).fetchone()[0],
    }

    failed = []
    for key, actual in checks.items():
        expected = EXPECTED[key]
        status = "✅" if actual == expected else "❌"
        print(f"{status} {key}: actual={actual}, expected={expected}")
        if actual != expected:
            failed.append(key)

    # 4) FK 정합성: variable_catalog.source_id → source_catalog
    orphans = con.execute("""
        SELECT v.var_id, v.source_id
        FROM variable_catalog v
        LEFT JOIN source_catalog s ON v.source_id = s.source_id
        WHERE s.source_id IS NULL
    """).fetchall()
    if orphans:
        print(f"❌ FK orphan 발견: {orphans}")
        failed.append("FK_orphan")
    else:
        print("✅ FK 정합성 (variable → source)")

    # 5) yaml 구조 검증
    with open(HERE / "sgg_alias.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    aliases = data.get("aliases", [])
    if not aliases:
        print("❌ sgg_alias.yaml: aliases 비어있음")
        failed.append("yaml_empty")
    else:
        required = {"old_sgg_name", "new_sgg_code", "changed_date", "reason"}
        for a in aliases:
            missing = required - set(a.keys())
            if missing:
                print(f"❌ yaml 필드 누락: {missing} in {a.get('old_sgg_name', '?')}")
                failed.append("yaml_field")
        if not failed or failed[-1] != "yaml_field":
            print(f"✅ sgg_alias.yaml: {len(aliases)}개 alias 구조 정상")

    con.close()

    print()
    if failed:
        print(f"❌ 검증 실패: {failed}")
        sys.exit(1)
    else:
        print("=" * 50)
        print("✅ ALL CATALOG CHECKS PASSED")
        print("=" * 50)


if __name__ == "__main__":
    run()
