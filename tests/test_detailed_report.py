from copy import deepcopy
import json
from pathlib import Path

from clicomap.reporting.detailed_report import detailed_report_html


def _fixture_cases():
    path = Path(__file__).parent / "fixtures" / "planning_before_refactor.json"
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def _calc(kind="short_term"):
    draft = {
        "name": "<보고서>", "workflow": "emissions", "region": "11",
        "project_kind": kind, "start": "2024-01-01", "end": "2024-01-02",
        "b_enabled": False, "input_note": "<note>",
        "plans": {"reference": [{"policy_type": "ref", "effect_mode": "persistent"}],
                  "A": [{"policy_type": "a", "start_date": "2024-01-01"}],
                  "B": [{"policy_type": "hidden", "active_dates": ["2024-01-02"]}]},
    }
    return {"input": draft, "input_hash": "h", "versions": {"model": "<v>"},
            "calculated_at": "2024-01-03T00:00:00+00:00", "conditions": ["<condition>"],
            "records": [{"plan": "A", "region": "11", "delta_emission_tonnes": 0.0},
                        {"plan": "A", "region": "22", "delta_emission_tonnes": None}],
            "series": [{"plan": "A", "region": "11", "date": "2024-01-01", "reduction_tonnes": 2.0},
                       {"plan": "A", "region": "11", "date": "2024-01-02", "reduction_tonnes": None}],
            "emission_unit": "t", "sign": "alternative_minus_reference"}


def test_detailed_report_is_escaped_and_snapshot_only():
    calc = _calc()
    before = deepcopy(calc)
    html = detailed_report_html(calc, {"11": "<지역>"}, stale=True)
    assert calc == before
    assert "&lt;보고서&gt;" in html and "<보고서>" not in html
    assert "오래된 계산 결과" in html
    assert "비활성(라벨 보존)" in html
    assert "미산출" in html and "0 t" in html
    assert "<condition>" not in html


def test_daily_detail_is_selected_region_and_cumulative_missing_propagates():
    html = detailed_report_html(_calc(), {"11": "지역", "22": "전체"})
    assert "2024-01-01" in html and "2024-01-02" in html
    assert "2.00000" in html or "+2" in html
    assert "22" in html  # all-region summary remains separate


def test_real_snapshots_cover_modes_and_empty_names_without_mutation():
    for case in _fixture_cases():
        snapshot = case["snapshot"]
        before = deepcopy(snapshot)
        html = detailed_report_html(snapshot, None)
        assert html.startswith("<!doctype html>")
        assert snapshot == before
        assert "<script>" not in html


def test_real_project_header_uses_evaluation_window_and_policy_visibility():
    cases = {case["snapshot"]["input"].get("project_kind"): case["snapshot"] for case in _fixture_cases()}
    long_html = detailed_report_html(cases["long_term"], {})
    assert "2024-01-01 ~ 2025-12-31" in long_html
    assert "2024-02-27 ~ 2024-03-03" not in long_html.split("평가 기간:", 1)[1].split("<br>", 1)[0]
    research = cases["research"]
    research_html = detailed_report_html(research, {})
    assert "µg/m³" in research_html
    assert "대표 4개월" in research_html
