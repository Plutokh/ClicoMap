"""Evidence scope and missing-data guards for the two historical vehicle cases."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from clicomap.planning.evidence_costs import evaluate_cost_ledger
from scripts.research import collect_vehicle_case_sources as collector

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "data/vehicle_policy_cases/2026-10-22"


def read(name):
    return json.loads((BUNDLE / name).read_text(encoding="utf-8"))


def test_case_receipts_are_current_and_unavailable_source_is_not_evidence():
    audit = read("audit.json")
    for name, expected in audit["outputs"].items():
        assert hashlib.sha256((BUNDLE / name).read_bytes()).hexdigest() == expected
    sources = {row["id"]:row for row in read("source_manifest.json")["sources"]}
    for fact in read("reviewed_facts.json")["facts"]:
        assert sources[fact["source_id"]]["status"] == "available"
    assert sources["seoul_grade5_inspection"]["status"] == "unavailable"


def test_bus_fiscal_outturn_replays_without_inventing_resources_or_health():
    bus = read("model_connections.json")["bus"]
    result = evaluate_cost_ledger(bus["ledger_entries"], region="11", period="2023-01-01/2023-12-31",
        price_year=2023, required_categories=["public_transfer", "private_resource", "resource_saving"], basis="program_total")
    assert result == bus["ledger_result"]
    assert result["fiscal_outlay_krw"] == 38_955_000_000
    assert result["covered_resource_cost_krw"] is None
    assert result["health_benefit_krw"] is None
    assert result["social_welfare_total_krw"] is None
    assert result["transfers_excluded_from_resource_cost"]


def test_city_annual_outturn_cannot_be_relabelled_as_gangnam_or_two_days():
    entries = read("model_connections.json")["bus"]["ledger_entries"]
    for region, period in [("11680", "2023-01-01/2023-12-31"), ("11", "2023-02-06/2023-02-07")]:
        with pytest.raises(ValueError, match="Region, exact period"):
            evaluate_cost_ledger(entries, region=region, period=period, price_year=2023,
                required_categories=["public_transfer"], basis="program_total")


def test_no_implicit_operating_calendar_or_effect_from_detections():
    connections = read("model_connections.json")
    schedule = connections["restriction"]["candidate_schedule"]
    assert schedule["active_dates"] is None
    assert schedule["time_activity_fraction"] is None
    assert "compliance_fraction" in connections["restriction"]["blocked_parameters"]
    assert not connections["automatic_app_import"] and not connections["policy_effect_validated"]


def test_source_collector_preserves_changed_existing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(collector, "ROOT", tmp_path)
    monkeypatch.setattr(collector, "RAW", tmp_path / "raw")
    (tmp_path / "raw").mkdir()
    original = tmp_path / "original.html"
    original.write_bytes(b"frozen original")
    target = tmp_path / "raw/case.html"
    target.write_bytes(b"preexisting different content")
    spec = dict(id="case", url="https://example.org/official", filename="case.html", reuse_path="original.html",
        original_retrieved_on="2026-10-15", expected_sha256=hashlib.sha256(original.read_bytes()).hexdigest())
    result = collector.collect(spec)
    assert result["status"] == "unavailable"
    assert target.read_bytes() == b"preexisting different content"
    assert original.read_bytes() == b"frozen original"


def test_fiscal_parent_and_component_cannot_be_double_counted():
    entries = copy.deepcopy(read("model_connections.json")["bus"]["ledger_entries"])
    duplicate = dict(entries[0], id="parent_total")
    entries.append(duplicate)
    with pytest.raises(ValueError, match="overlapping"):
        evaluate_cost_ledger(entries, region="11", period="2023-01-01/2023-12-31", price_year=2023,
            required_categories=["public_transfer"], basis="program_total")
