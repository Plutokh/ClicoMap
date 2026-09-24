import csv
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.daily_export import export_daily_csv
from clicomap.planning.documents import fingerprint


def _request(kind="short_term", b=True):
    return {"name": "fixture", "workflow": "emissions", "region": "11110", "project_kind": kind,
            "end_year": 2025, "reference_mode": "planned", "plans": {"reference": [], "A": [], "B": []},
            "reductions": {"reference": 0., "A": 0., "B": 0.}, "b_enabled": b, "year": 2024,
            "period_mode": "custom" if kind == "short_term" else "multi_year", "start": "2024-01-01",
            "end": "2024-01-03" if kind == "short_term" else "2024-12-31", "base_year": 2023,
            "pollutant": "NOx", "activity": 0., "factor": 0., "background": "shared", "max_km": 180.,
            "decay_km": 70., "spill": .35, "sensitivity": None, "input_note": "", "example": False}


def _rows(codes=("11110", "11140"), dates=("2024-01-01", "2024-01-02", "2024-01-03"), active=False):
    out = []
    for day in dates:
        for code in codes:
            out.append(dict(sgg_code=code, date=pd.Timestamp(day), reference_emission_tonnes=0.72,
                scenario_emission_tonnes=0.0 if active and code == "11110" else 0.72,
                delta_emission_tonnes=-0.72 if active and code == "11110" else 0., reduction_tonnes=0.72 if active and code == "11110" else 0.,
                reference_emission_tpy=262.8, scenario_emission_tpy=0. if active and code == "11110" else 262.8,
                delta_emission_tpy=-262.8 if active and code == "11110" else 0., neighbor_emission_exposure_tpy=0.,
                policy_active=active and code == "11110", policy_scheduled=active and code == "11110",
                weather_fallback=False, targeted=active and code == "11110"))
    return pd.DataFrame(out)


def _calculation(monkeypatch, b=True):
    req = _request(b=b)
    chunks = [_rows(active=plan == "A") for plan in ("A", "B")]
    monkeypatch.setattr("clicomap.planning.daily_export.simulate_project", lambda *a, **k: iter([chunks.pop(0)]))
    records = []
    for plan in ("A", "B") if b else ("A",):
        frame = _rows(active=plan == "A")
        records.extend(dict(region=code, plan=plan, **{field: (frame.loc[frame.sgg_code == code, field].sum() if "tonnes" in field else frame.loc[frame.sgg_code == code, field].mean()) for field in ("reference_emission_tonnes", "scenario_emission_tonnes", "delta_emission_tonnes", "reduction_tonnes", "reference_emission_tpy", "scenario_emission_tpy", "delta_emission_tpy", "neighbor_emission_exposure_tpy")}, evaluated_days=3, active_days=3 if plan == "A" and code == "11110" else 0, scheduled_days=3 if plan == "A" and code == "11110" else 0, weather_fallback_fraction=0., targeted=plan == "A" and code == "11110") for code in ("11110", "11140"))
    calc = {"input": req, "input_hash": fingerprint(req), "versions": {"v": "1"}, "records": records}
    return calc, PlanningInputs(("11110", "11140"), {"v": "1"}, pd.DataFrame(), pd.DataFrame())


def test_export_flags_and_reference_a_b(monkeypatch, tmp_path):
    calc, inputs = _calculation(monkeypatch)
    result = export_daily_csv(calc, inputs, tmp_path / "daily.csv", {"11110": "One", "11140": "Two"})
    rows = list(csv.DictReader((tmp_path / "daily.csv").open(encoding="utf-8-sig")))
    assert result["row_count"] == 12
    assert sum(int(r["active_days"]) for r in rows if r["plan"] == "A" and r["region"] == "11110") == 3
    assert {r["plan"] for r in rows} == {"A", "B"}
    assert all(r["mass_unit"] == "t" for r in rows)


def test_missing_baseline_is_empty_and_failure_preserves_destination(monkeypatch, tmp_path):
    calc, inputs = _calculation(monkeypatch, b=False)
    calc["records"][0]["reference_emission_tonnes"] = None
    target = tmp_path / "daily.csv"
    target.write_text("old", encoding="utf-8")
    with pytest.raises(ValueError):
        export_daily_csv(calc, inputs, target, {})
    assert target.read_text(encoding="utf-8") == "old"
