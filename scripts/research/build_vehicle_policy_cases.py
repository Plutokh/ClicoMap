"""Audit reviewed case evidence and build research-only model connection receipts.

Run at the repository root with .venv-policy/Scripts/python.exe -X utf8.
Reads frozen inputs; never edits app defaults, inventories or trained models.
"""
import csv
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.planning.evidence_costs import evaluate_cost_ledger

BUNDLE = ROOT / "data/vehicle_policy_cases/2026-10-22"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(name, payload):
    (BUNDLE / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="\n")


def check_facts(reviewed, manifest):
    sources = {row["id"]: row for row in manifest["sources"]}
    facts = reviewed["facts"]
    assert len({row["id"] for row in facts}) == len(facts), "Duplicate fact identifiers"
    cases = {row["id"] for row in reviewed["cases"]}
    for row in facts:
        assert row["case_id"] in cases and row["locator"] and row["unit"] and row["scope"]
        assert row["status"] in {"announced_rule", "reported_actual", "target", "budget", "administrative_allocation", "ceiling", "plan"}
        assert sources[row["source_id"]]["status"] == "available", "Unavailable source used as evidence"
        assert row["value"] is not None, "Missing measurements belong in the gap register"
        if isinstance(row["value"], (int, float)):
            assert row["value"] >= 0
    return {row["id"]: row for row in facts}


def profile_local_context():
    sources, coverage = [], []
    start, end = pd.Timestamp("2023-12-01"), pd.Timestamp("2024-03-31")
    for name, measures in [("pm25_sgg_daily.parquet", ["pm25"]),
                           ("weather_sgg_daily.parquet", ["wind_speed_mean_ms", "pblh_m", "temperature_2m_c"])]:
        path = ROOT / "clicomap/data/processed" / name
        frame = pd.read_parquet(path)
        days = pd.date_range(start, end)
        selected = frame.loc[frame.sgg_code.astype(str).str.startswith("11") & frame.date.between(start, end)]
        assert not selected.duplicated(["sgg_code", "date"]).any(), "Duplicate district/date"
        for region, scope in [("11", selected), ("11680", selected.loc[selected.sgg_code.eq("11680")])]:
            districts = scope.sgg_code.nunique()
            expected = 25 * len(days) if region == "11" else len(days)
            valid = scope[measures].notna().all(axis=1)
            real = int(scope.is_real.eq(True).sum()) if "is_real" in scope else None
            coverage.append(dict(dataset=name, region=region, period="2023-12-01/2024-03-31",
                expected_rows=expected, rows=len(scope), districts=int(districts), nonnull_rows=int(valid.sum()),
                source_marked_real_rows=real, quality_flags={str(k):int(v) for k,v in scope.quality_flag.value_counts().items()},
                measure_nonnull={col:int(scope[col].notna().sum()) for col in measures},
                duplicate_keys=0, interpretation="일별 관측/재분석 맥락 자료. 정책 인과효과 검증·기상 보정 완료를 의미하지 않음."))
        sources.append(dict(path=path.relative_to(ROOT).as_posix(), sha256=digest(path), role="context_only"))
    for relative, role in [
        ("clicomap/data/processed/capss_sector_yearly.parquet", "annual_emissions_not_grade5_or_bus_inventory"),
        ("data/road_model_inputs/2026-10-07/ts_daily_vkt_by_type_fuel.csv", "2023_2024_province_proxy_not_case_fleet"),
        ("data/road_model_inputs/2026-10-07/seoul_fleet_by_district_type_fuel_use.csv", "2026_08_stock_not_same_year"),
        ("data/municipal_population/population.csv", "2024_12_population_not_2023_case_baseline"),
        ("data/long_term_history/2026-10-15/reviewed.json", "previous_review_reused_no_recalibration"),
        ("data/policy_reliability/2026-10-13/implementation_records.csv", "previous_enforcement_record_reused"),
        ("data/road_model_inputs/2026-10-07/manifest.json", "CAPSS_manual_and_TS_raw_provenance")]:
        path = ROOT / relative
        sources.append(dict(path=relative, sha256=digest(path), role=role))
    vkt = pd.read_csv(ROOT / "data/road_model_inputs/2026-10-07/ts_daily_vkt_by_type_fuel.csv")
    subset = vkt.loc[vkt.year.eq(2023) & vkt.region.eq("서울") & vkt.vehicle_type.eq("승합차") & ~vkt.aggregate_row]
    return dict(sources=sources, seasonal_coverage=coverage,
        ts_bus_context=subset[["year", "vehicle_type", "fuel", "km_per_vehicle_day"]].to_dict("records"),
        ts_warning="승합차 전체 용도·연료군 평균. 기타연료를 전기 또는 CNG로 분리할 수 없고 시내·마을버스 실제 VKT가 아님.",
        forbidden_joins=["서울시 전체 실적을 강남구 인구·등록 비중으로 배분", "2026 차량 구성으로 2023 CAPSS 분할",
                        "등록 순증을 정책에 따른 경유차 대체 대수로 간주", "관측 PM 전후 차이를 차량규제 단독 효과로 간주"])


def build_connections(facts, manifest):
    period = "2023-01-01/2023-12-31"
    source = next(row for row in manifest["sources"] if row["id"] == "seoul_2023_accounts")
    common = dict(region="11", period=period, price_year=2023, basis="program_total",
                  stage="settlement", source=source["url"], raw_sha256=source["sha256"],
                  locator="PDF 27, 버스 행; 국비 포함 결산. 버스 외 사업비·저상지원·민간투자 미포함.")
    entries = []
    for fact_id in ("bus_current_subsidy", "bus_carried_subsidy"):
        entries.append(dict(common, id=fact_id, overlap_group=fact_id, category="public_transfer",
                            amount_krw=facts[fact_id]["value"] * 1_000_000))
    for item, category in [("bus_gross_private_resources", "private_resource"),
                            ("bus_operating_resource_savings", "resource_saving")]:
        entries.append(dict(common, id=item, overlap_group=item, category=category, amount_krw=None,
                            subsidy_basis="gross_resource", missing_reason="대상 버스·차고지별 구입/운영 및 무정책 대안 자료 미확보"))
    result = evaluate_cost_ledger(entries, region="11", period=period, price_year=2023,
                                 required_categories=["public_transfer", "private_resource", "resource_saving"], basis="program_total")
    return dict(version=1, automatic_app_import=False, policy_effect_validated=False,
        restriction=dict(case_id="seoul_grade5_season5", suggested_policy_type="vehicle_restriction",
            ready_for_history=["restriction_start", "restriction_end", "restriction_start_hour", "restriction_end_hour",
                               "restriction_weekdays", "restriction_target", "restriction_exemptions", "detections_season5", "detections_season4"],
            candidate_schedule=dict(start="2023-12-01", end="2024-03-31", daily_start_hour=6, daily_end_hour=21,
                target_group=facts["restriction_target"]["value"], active_dates=None, time_activity_fraction=None),
            blocked_parameters=["eligible_fraction/reduction_pct as emissions contribution", "excluded_fraction", "compliance_fraction",
                                "activity_reduction_fraction", "time_activity_fraction", "active_dates", "incremental_costs"],
            blocked_outputs=["validated_avoided_emissions", "validated_pm25_reduction", "validated_health_benefit", "social_net_benefit"],
            restrictions=["assistant.engine.validate_spec days 1..30: 전체 계절은 현 도우미 계산 범위 밖; 날짜 분할 또는 별도 연구경로 필요",
                          "assistant.engine.build_request는 연속일을 시행일로 생성하므로 평일·공휴일 달력을 확인한 active_dates 어댑터 필요",
                          "scenarios.policy_schedule는 일반 운행제한 입력을 허용하나 일부 UI·policy_actions는 차량2부제/50%로 표기; 본 사례는 2부제 아님",
                          "과태료는 위반자와 공공 간 이전. 고정/일당 정책비용으로 연결 금지"]),
        bus=dict(case_id="seoul_ebus_2023", suggested_policy_type="ev_transition",
            supported_vehicles=facts["bus_current_count"]["value"] + facts["bus_carried_count"]["value"],
            supported_count_basis="당해+이월 지원 실적; 신규투입일·교체 대상·정책 추가성이 확인된 전환 대수는 아님",
            ledger_entries=entries, ledger_result=result,
            ready_for_history=[key for key in facts if key.startswith("bus_")],
            blocked_parameters=["replaced_fuel_and_age", "cohort_service_start", "counterfactual_natural_replacement", "case_vkt_and_speed",
                                "nox_and_pm_emission_factors", "purchase_charging_and_opex", "discount_rate_and_lifetime"],
            blocked_outputs=["validated_avoided_emissions", "validated_pm25_reduction", "validated_health_benefit", "investor_npv", "investor_irr"],
            restrictions=["2024 승용차 보조금 기본값 ev_subsidies.py를 전기버스 실제 단가로 전용 금지",
                          "도입347대를 기존 EV 전환 비율에 넣으려면 동일 대상 차량군의 분모와 배출 가중 필요",
                          "planning의 장기 평가 최대5년은 버스 전 수명 현금흐름 평가 범위와 다를 수 있음",
                          "기존 activity_costs 대표 승용차·인구비례 비용 경로를 버스 실측 투자비로 간주 금지"]),
        next_model_design=dict(emissions="차종×연료×연식×속도×시점별 VKT × EF; 열화·냉간·DPF·비배기와 우회/대체차량을 별도 합산",
            concentration="동일 기상·경계조건의 화학수송모형 정책/기준 쌍 또는 검증된 반응표; 전구물질 간 비선형 상호작용 보존",
            bus_deployment="투입일 코호트별 운행량·차량생존·충전용량·자연교체 기준 비교; 전기차 비배기와 역외 발전 배출 경계 명시",
            finance="사업자 현금흐름 NPV/IRR과 공공 예산·사회 자원비용·건강편익을 다른 원장으로 유지",
            current_model="현재 regional.PolicyScenario.fraction은 비율 곱 기반이다. 급성건강 함수는 지수형이지만 배출→PM2.5 대표 선형 환산은 검증되지 않았다. 이번 자료가 이를 비선형 실증모형으로 바꾸지는 않는다."))


def main():
    reviewed = json.loads((BUNDLE / "reviewed_facts.json").read_text(encoding="utf-8"))
    manifest = json.loads((BUNDLE / "source_manifest.json").read_text(encoding="utf-8"))
    for source in manifest["sources"]:
        if source["status"] == "available":
            assert digest(ROOT / source["path"]) == source["sha256"], source["id"]
    facts = check_facts(reviewed, manifest)
    columns = list(reviewed["facts"][0])
    with (BUNDLE / "reviewed_facts.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(reviewed["facts"])
    context = profile_local_context()
    dump("context_inventory.json", context)
    connection = build_connections(facts, manifest)
    dump("model_connections.json", connection)
    with (BUNDLE / "gaps_and_assumptions.csv").open(encoding="utf-8-sig", newline="") as stream:
        gaps = list(csv.DictReader(stream))
    assert len({row["id"] for row in gaps}) == len(gaps)
    assert all(row["current_value"] == "" and row["reason"] for row in gaps)
    for row in context["seasonal_coverage"]:
        assert row["rows"] <= row["expected_rows"] and row["duplicate_keys"] == 0
    results = connection["bus"]["ledger_result"]
    assert results["fiscal_outlay_krw"] == 38_955_000_000
    assert results["covered_resource_cost_krw"] is None and results["health_benefit_krw"] is None
    outputs = ["reviewed_facts.json", "reviewed_facts.csv", "source_catalog.json", "source_manifest.json",
               "context_inventory.json", "model_connections.json", "gaps_and_assumptions.csv"]
    receipt = dict(version=1, checks=dict(source_hashes=True, unique_fact_ids=True, available_fact_sources=True,
        no_missing_to_zero=True, exact_cost_scope=True, transfers_excluded_from_resources=True),
        facts=len(facts), available_originals=sum(s["status"] == "available" for s in manifest["sources"]),
        unavailable_originals=sum(s["status"] != "available" for s in manifest["sources"]),
        gap_items=sum(g["status"] == "missing" for g in gaps), assumption_candidates=sum(g["status"] == "assumption_candidate" for g in gaps),
        fiscal_outlay_krw=results["fiscal_outlay_krw"], validated_policy_effect=False,
        outputs={name:digest(BUNDLE/name) for name in outputs}, builder_sha256=digest(Path(__file__)))
    dump("audit.json", receipt)
    print(json.dumps({k:v for k,v in receipt.items() if k not in ("outputs", "builder_sha256")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
