"""Pure, validated all-region daily export for project calculation snapshots."""

from __future__ import annotations

import csv
import json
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
from .policy_goals import comparison_basis
from .industrial_shutdown import active_shutdowns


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
_MASS_FIELDS = _FIELDS[5:9]
_RATE_FIELDS = _FIELDS[9:13]
_SUM_FIELDS = (*_MASS_FIELDS, *_RATE_FIELDS, "weather_fallback_fraction")
_DAY_FIELDS = ("evaluated_days", "active_days", "scheduled_days")
_CSV_BATCH_ROWS = 10_000


def _export_fields(calculation):
    # Preserve the exact existing CSV contract for plans without goal inputs.
    fields = (*_FIELDS, 'comparison_basis') if comparison_basis(calculation['input']) != '세부 가정 기반' else _FIELDS
    fields = (*fields, 'shutdown_sources') if active_shutdowns(calculation['input']) else fields
    if 'road_comparison' in calculation['input']:
        fields = (*fields, 'source_sector', 'activity_annual_fraction', 'activity_profile_mode', 'activity_profile_source')
    return fields


def _validate_chunk(chunk, codes, start, end):
    if not {"date", "sgg_code"} <= set(chunk.columns):
        raise ValueError("daily export chunk requires region and date columns")
    if (chunk.empty or not pd.api.types.is_datetime64_any_dtype(chunk.date)
            or chunk.date.dt.tz is not None or chunk.date.dt.year.nunique() != 1):
        raise ValueError("daily export chunk must contain exactly one year")
    year = int(chunk.date.dt.year.dropna().iloc[0])
    dates = pd.date_range(max(start, pd.Timestamp(year, 1, 1)),
                          min(end, pd.Timestamp(year, 12, 31)))
    regions = chunk.sgg_code.astype(str)
    # Membership, cardinality and uniqueness prove the complete Cartesian grid
    # without constructing hundreds of thousands of Python (region, day) pairs.
    identities = pd.DataFrame({"region": regions, "date": chunk.date})
    if (len(chunk) != len(codes) * len(dates) or not regions.isin(codes).all()
            or not chunk.date.isin(dates).all() or identities.duplicated().any()):
        raise ValueError("daily export chunk has missing, duplicate, or out-of-window rows")
    return year, regions


def _export_frame(chunk, regions, names, plan, calculation, versions_json):
    # Select only exported values; the engine also carries bulky, unused metadata.
    frame = chunk.reindex(columns=(*_MASS_FIELDS, *_RATE_FIELDS)).copy()
    frame["targeted"] = chunk.get("targeted", None)
    frame["region"] = regions
    labels = {code: names.get(str(code), names.get(code, "")) for code in chunk.sgg_code.unique()}
    frame["region_name"] = chunk.sgg_code.map(labels)
    frame["plan"] = plan
    frame["pollutant"] = calculation["input"]["pollutant"]
    date_labels = {day: day.strftime("%Y-%m-%d") for day in chunk.date.unique()}
    frame["date"] = chunk.date.map(date_labels)
    frame["evaluated_days"] = 1
    frame["active_days"] = chunk.get("policy_active", pd.Series(False, index=chunk.index)).astype(bool).astype(int)
    frame["scheduled_days"] = chunk.get("policy_scheduled", pd.Series(False, index=chunk.index)).astype(bool).astype(int)
    frame["weather_fallback_fraction"] = chunk.get("weather_fallback", np.nan)
    frame["mass_unit"] = "t"
    frame["rate_unit"] = "t/year equivalent"
    frame["sign"] = "alternative_minus_reference"
    frame["input_hash"] = calculation["input_hash"]
    frame["data_versions"] = versions_json
    fields = _export_fields(calculation)
    if 'comparison_basis' in fields:
        frame["comparison_basis"] = comparison_basis(calculation['input'], plan)
    if 'shutdown_sources' in fields:
        from .industrial_shutdown import sources_json
        frame['shutdown_sources'] = sources_json(calculation['input'], plan)
    if 'road_comparison' in calculation['input']:
        from .road_comparison import activity_weights, SECTOR
        profile = calculation['input']['road_comparison']['profile']
        frame['source_sector'] = SECTOR
        frame['activity_annual_fraction'] = chunk.date.map(activity_weights(calculation['input']))
        frame['activity_profile_mode'] = profile['mode']
        frame['activity_profile_source'] = profile['source']
    return frame.loc[:, list(fields)]


def _chunk_totals(frame):
    numeric = frame[list(_SUM_FIELDS)]
    numeric = numeric.where(numeric.notna(), np.nan).astype(float)
    grouped = numeric.groupby(frame.region, sort=False)
    counts = grouped.size()
    # One missing day must invalidate the whole period, including across years.
    totals = grouped.sum(min_count=1).where(grouped.count().eq(counts, axis=0))
    totals[list(_DAY_FIELDS)] = frame.groupby("region", sort=False)[list(_DAY_FIELDS)].sum()
    totals["targeted"] = frame.targeted.astype(bool).groupby(frame.region, sort=False).any()
    return totals


def _same(a, b):
    if pd.isna(a) and pd.isna(b):
        return True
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
    if 'multi_species' in request:
        raise ValueError('다물질 계산은 저장된 물질별 원장 CSV를 사용하세요. 기존 전체 지역 엔진으로 재계산하지 않습니다.')
    start_key = _revision_state(inputs.cache_key)
    if start_key != tuple(tuple(r) for r in inputs.cache_key or ()):
        raise ValueError('planning input revisions changed before export; reload and recalculate')
    input_paths = {str(Path(r[0]).resolve()) for r in inputs.cache_key or () if isinstance(r, (tuple, list)) and r}
    if calculation.get("input_hash") != fingerprint(request):
        raise ValueError("calculation input hash mismatch")
    if calculation.get("versions") != inputs.versions:
        raise ValueError("calculation data versions mismatch")
    if not inputs.codes or len(set(inputs.codes)) != len(inputs.codes) or inputs.capss is None or inputs.edges is None:
        raise ValueError("daily export requires complete planning inputs")
    validate_draft(request, list(inputs.codes), [])
    from .policy_readiness import validate_automatic_claims
    validate_automatic_claims(request, inputs.capss, inputs.target_context)
    emissions, annual_weights = inputs.capss, None
    if 'road_comparison' in request:
        from .road_comparison import road_inventory, activity_weights, validate_saved_analysis
        validate_saved_analysis(calculation)
        emissions, annual_weights = road_inventory(request, emissions), activity_weights(request)
    start, end = evaluation_window(request)
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    days = (end - start).days + 1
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
            writer = csv.writer(fd)
            writer.writerow(_export_fields(calculation))
            for plan in plans:
                policies = [PolicyScenario(**s) for s in request["plans"][plan]]
                chunks = simulate_project(emissions, inputs.edges, inputs.codes, policies,
                    start, end, request["base_year"], request["pollutant"], policies_ref, pathway,
                    inputs.weather, request["max_km"], request["decay_km"], request["spill"],
                    request["background"], annual_weights=annual_weights, progress=progress)
                for chunk in chunks:
                    year, regions = _validate_chunk(chunk, inputs.codes, start, end)
                    if (plan, year) in years_seen:
                        raise ValueError("duplicate annual export chunk")
                    years_seen.add((plan, year))
                    frame = _export_frame(chunk, regions, names, plan, calculation, versions_json)
                    partial = _chunk_totals(frame)
                    if plan in totals:
                        previous = totals[plan]
                        combined = previous + partial
                        combined["targeted"] = previous.targeted | partial.targeted
                        totals[plan] = combined
                    else:
                        totals[plan] = partial
                    # Keep csv's scalar formatting, quoting and CRLF exactly as
                    # before. Bound boxed scalar buffers independently of region
                    # count rather than boxing the entire annual frame at once.
                    for first in range(0, len(frame), _CSV_BATCH_ROWS):
                        batch = frame.iloc[first:first + _CSV_BATCH_ROWS]
                        output = batch.astype(object).where(batch.notna(), None)
                        writer.writerows(output.itertuples(index=False, name=None))
                        del batch, output
                    row_count += len(frame)
                    del frame, chunk
        if _revision_state(inputs.cache_key) != start_key:
            raise ValueError("planning input revisions changed during export")
        expected_years = {(plan, year) for plan in plans for year in set(pd.date_range(start, end).year)}
        if years_seen != expected_years:
            raise ValueError("daily export has missing annual chunks")
        for key, expected in summary.items():
            code, plan = key
            if plan not in totals or code not in totals[plan].index:
                raise ValueError("daily export has missing region/plan rows")
            vals = totals[plan].loc[code]
            for field in _MASS_FIELDS:
                _check_total(vals[field], expected.get(field), field)
            for field in _RATE_FIELDS:
                _check_total(vals[field] / vals["evaluated_days"], expected.get(field), field)
            for field in _DAY_FIELDS:
                _check_total(vals[field], expected.get(field), field)
            weather = vals["weather_fallback_fraction"] / vals["evaluated_days"]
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
