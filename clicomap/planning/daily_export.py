"""Pure, validated all-region daily export for project calculation snapshots."""

from __future__ import annotations

import csv
import json
import math
import os
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from clicomap.scenarios.assessment import ReferencePathway
from clicomap.scenarios.project_assessment import simulate_project
from clicomap.scenarios.regional import PolicyScenario
from clicomap.utils.file_revision import file_revision

from .contracts import PlanningInputs
from .documents import fingerprint
from .drafts import active_reference, evaluation_window
from .validation import validate_draft


_PLANS = ("A", "B")
_FIELDS = (
    "region", "region_name", "plan", "pollutant", "date",
    "reference_emission_tonnes", "scenario_emission_tonnes",
    "delta_emission_tonnes", "reduction_tonnes",
    "reference_emission_tpy", "scenario_emission_tpy", "delta_emission_tpy",
    "neighbor_emission_exposure_tpy", "evaluated_days", "active_days",
    "scheduled_days", "weather_fallback_fraction", "targeted", "mass_unit",
    "rate_unit", "sign", "input_hash", "data_versions",
)


def _same(a, b):
    if pd.isna(a) and pd.isna(b):
        return True
    if isinstance(a, (float, np.floating)) and math.isnan(a):
        return isinstance(b, (float, np.floating)) and math.isnan(b)
    return a == b


def _validate_summary(calculation, codes, plans):
    records = calculation.get("records")
    if not isinstance(records, list):
        raise ValueError("calculation records are missing")
    expected = {(str(code), plan) for code in codes for plan in plans}
    actual = {(str(row.get("region")), row.get("plan")) for row in records}
    if actual != expected or len(records) != len(expected):
        raise ValueError("calculation summary has missing or duplicate region/plan identities")
    return {(str(row["region"]), row["plan"]): row for row in records}


def _check_total(got, expected, field):
    if not _same(got, expected):
        if isinstance(got, (int, float, np.number)) and isinstance(expected, (int, float, np.number)):
            if (pd.isna(got) and pd.isna(expected)) or np.isclose(got, expected, rtol=1e-9, atol=1e-10, equal_nan=True):
                return
        raise ValueError(f"calculation summary mismatch for {field}")


def _strict_sum(values):
    values = pd.Series(values, dtype="float64")
    return values.sum() if values.notna().all() else np.nan


def _revision_state(cache_key):
    state = []
    for revision in cache_key or ():
        if isinstance(revision, (tuple, list)) and revision and isinstance(revision[0], (str, os.PathLike)):
            path = Path(revision[0])
            state.append(file_revision(path))
    return tuple(state)


def export_daily_csv(calculation, inputs: PlanningInputs, destination: Path, names: dict,
                     progress=None) -> dict:
    """Export a validated long/short project snapshot as an atomic UTF-8-SIG CSV.

    The engine is consumed in annual chunks, so only one chunk and the output
    staging file are resident at a time.  The destination is replaced only
    after all generated totals and identities match the saved calculation.
    """
    if not isinstance(calculation, dict) or calculation.get("input", {}).get("project_kind") not in ("long_term", "short_term"):
        raise ValueError("daily export requires a long_term or short_term calculation")
    request = calculation["input"]
    start_key = _revision_state(inputs.cache_key)
    input_paths = {str(Path(r[0]).resolve()) for r in inputs.cache_key or () if isinstance(r, (tuple, list)) and r}
    if calculation.get("input_hash") != fingerprint(request):
        raise ValueError("calculation input hash mismatch")
    if calculation.get("versions") != inputs.versions:
        raise ValueError("calculation data versions mismatch")
    if not inputs.codes or len(set(inputs.codes)) != len(inputs.codes) or inputs.capss is None or inputs.edges is None:
        raise ValueError("daily export requires complete planning inputs")
    validate_draft(request, list(inputs.codes), [])
    start, end = evaluation_window(request)
    days = (pd.Timestamp(end) - pd.Timestamp(start)).days + 1
    if days <= 0 or days > 5 * 366:
        raise ValueError("daily export supports at most five years")
    if request["project_kind"] == "short_term" and days > 30:
        raise ValueError("short_term daily export supports at most 30 days")
    plans = _PLANS if request.get("b_enabled") else ("A",)
    summary = _validate_summary(calculation, inputs.codes, plans)
    names = names or {}
    versions_json = json.dumps(inputs.versions, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    policies_ref = [PolicyScenario(**s) for s in active_reference(request)]
    pathway = ReferencePathway(request["activity"], request["factor"])
    destination = Path(destination)
    if str(destination.resolve()) in input_paths:
        raise ValueError("destination must not overwrite an input revision file")
    destination.parent.mkdir(parents=True, exist_ok=True)
    totals = {}
    years_seen = set()
    row_count = 0
    fd_num, temp_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(fd_num, "w", encoding="utf-8-sig", newline="") as fd:
            writer = csv.DictWriter(fd, fieldnames=_FIELDS, extrasaction="raise")
            writer.writeheader()
            for plan in plans:
                policies = [PolicyScenario(**s) for s in request["plans"][plan]]
                chunks = simulate_project(inputs.capss, inputs.edges, inputs.codes, policies,
                    start, end, request["base_year"], request["pollutant"], policies_ref, pathway,
                    inputs.weather, request["max_km"], request["decay_km"], request["spill"],
                    request["background"], progress=progress)
                for chunk in chunks:
                    if chunk.empty or chunk.date.dt.year.nunique() != 1:
                        raise ValueError("daily export chunk must contain exactly one year")
                    year = int(chunk.date.dt.year.iloc[0])
                    if (plan, year) in years_seen:
                        raise ValueError("duplicate annual export chunk")
                    years_seen.add((plan, year))
                    expected_grid = {(code, day) for code in inputs.codes for day in pd.date_range(f"{year}-01-01", f"{year}-12-31") if pd.Timestamp(start) <= day <= pd.Timestamp(end)}
                    actual_grid = {(str(code), pd.Timestamp(day)) for code, day in zip(chunk.sgg_code, chunk.date)}
                    if actual_grid != expected_grid:
                        raise ValueError("daily export chunk has missing, duplicate, or out-of-window rows")
                    for row in chunk.itertuples(index=False):
                        values = row._asdict()
                        code = str(values["sgg_code"])
                        key = (code, plan)
                        acc = totals.setdefault(key, {"mass": {}, "rate": {}, "evaluated_days": 0, "active_days": 0, "scheduled_days": 0, "weather_sum": 0., "weather_count": 0, "targeted": False})
                        for field in ("reference_emission_tonnes", "scenario_emission_tonnes", "delta_emission_tonnes", "reduction_tonnes"):
                            value = values.get(field)
                            stat = acc["mass"].setdefault(field, [0., False])
                            if pd.isna(value): stat[1] = True
                            elif not stat[1]: stat[0] += float(value)
                        for field in ("reference_emission_tpy", "scenario_emission_tpy", "delta_emission_tpy", "neighbor_emission_exposure_tpy"):
                            value = values.get(field); stat = acc["rate"].setdefault(field, [0., 0, False])
                            if pd.isna(value): stat[2] = True
                            elif not stat[2]: stat[0] += float(value); stat[1] += 1
                        acc["evaluated_days"] += 1
                        acc["active_days"] += int(bool(values.get("policy_active")))
                        acc["scheduled_days"] += int(bool(values.get("policy_scheduled")))
                        weather = values.get("weather_fallback")
                        if not pd.isna(weather): acc["weather_sum"] += float(weather); acc["weather_count"] += 1
                        acc["targeted"] = bool(acc["targeted"] or values.get("targeted"))
                        output_row = {
                            "region": code, "region_name": names.get(code, names.get(values["sgg_code"], "")), "plan": plan, "pollutant": request["pollutant"], "date": pd.Timestamp(values["date"]).strftime("%Y-%m-%d"),
                            **{f: values.get(f) for f in ("reference_emission_tonnes", "scenario_emission_tonnes", "delta_emission_tonnes", "reduction_tonnes", "reference_emission_tpy", "scenario_emission_tpy", "delta_emission_tpy", "neighbor_emission_exposure_tpy")},
                            "evaluated_days": 1, "active_days": int(bool(values.get("policy_active"))), "scheduled_days": int(bool(values.get("policy_scheduled"))), "weather_fallback_fraction": values.get("weather_fallback", np.nan), "targeted": values.get("targeted"),
                            "mass_unit": "t", "rate_unit": "t/year equivalent", "sign": "alternative_minus_reference",
                            "input_hash": calculation["input_hash"], "data_versions": versions_json,
                        }
                        writer.writerow({k: (None if pd.isna(v) else v) for k, v in output_row.items()})
                        row_count += 1
        if _revision_state(inputs.cache_key) != start_key:
            raise ValueError("planning input revisions changed during export")
        expected_years = {(plan, year) for plan in plans for year in set(pd.date_range(start, end).year)}
        if years_seen != expected_years:
            raise ValueError("daily export has missing annual chunks")
        for key, expected in summary.items():
            vals = totals.get(key)
            if vals is None:
                raise ValueError("daily export has missing region/plan rows")
            for field in ("reference_emission_tonnes", "scenario_emission_tonnes", "delta_emission_tonnes", "reduction_tonnes"):
                stat = vals["mass"][field]; got = np.nan if stat[1] else stat[0]
                _check_total(got, expected.get(field), field)
            for field in ("reference_emission_tpy", "scenario_emission_tpy", "delta_emission_tpy", "neighbor_emission_exposure_tpy"):
                stat = vals["rate"][field]; got = np.nan if stat[2] else stat[0] / stat[1]
                _check_total(got, expected.get(field), field)
            for field in ("evaluated_days", "active_days", "scheduled_days"):
                _check_total(vals[field], expected.get(field), field)
            weather = np.nan if not vals["weather_count"] else vals["weather_sum"] / vals["weather_count"]
            _check_total(weather, expected.get("weather_fallback_fraction"), "weather_fallback_fraction")
            _check_total(vals["targeted"], expected.get("targeted"), "targeted")
        os.replace(temp_name, destination)
    except Exception:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise
    return {"path": str(destination), "row_count": row_count, "input_hash": calculation["input_hash"]}
