"""Batch export guards and scalar CSV compatibility on independent small inputs."""
import csv
from copy import deepcopy
import io
import json

import pandas as pd
import pytest

from clicomap.planning import daily_export as exporter
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.documents import fingerprint
from clicomap.planning.drafts import new_draft


MASS = ("reference_emission_tonnes", "scenario_emission_tonnes",
        "delta_emission_tonnes", "reduction_tonnes")
RATE = ("reference_emission_tpy", "scenario_emission_tpy",
        "delta_emission_tpy", "neighbor_emission_exposure_tpy")
FIELDS = ("region", "region_name", "plan", "pollutant", "date", *MASS, *RATE,
          "evaluated_days", "active_days", "scheduled_days", "weather_fallback_fraction",
          "targeted", "mass_unit", "rate_unit", "sign", "input_hash", "data_versions")


@pytest.fixture
def batch_case(monkeypatch):
    codes = ("01110", "11140")
    draft = new_draft("emissions", codes[0], project_kind="short_term")
    draft.update(start="2024-12-30", end="2025-01-03", year=2024, end_year=2025)
    versions = {"response_model": '한글,"quoted"\nversion', "nested": {"value": 1}}
    rows = []
    for day in pd.date_range(draft["start"], draft["end"]):
        for code in (codes[0], 11140):
            rate = 1.2345678901234567 if day.year == 2024 else 9.876543210987654
            rows.append(dict(sgg_code=code, date=day,
                reference_emission_tonnes=rate / 365, scenario_emission_tonnes=rate / 730,
                delta_emission_tonnes=-rate / 730, reduction_tonnes=rate / 730,
                reference_emission_tpy=rate, scenario_emission_tpy=rate / 2,
                delta_emission_tpy=-rate / 2, neighbor_emission_exposure_tpy=-0.0,
                policy_active=day.year == 2024, policy_scheduled=day.day % 2 == 1,
                weather_fallback=day.year == 2025, targeted=day.year == 2024,
                unused_engine_metadata={"large": ["not exported"] * 20}))
    daily = pd.DataFrame(rows)
    # Unsorted rows and nonconsecutive indexes must not change the serialization order.
    chunks = [part.iloc[::-1].copy() for _, part in daily.groupby(daily.date.dt.year)]
    records = []
    for code in codes:
        part = [row for row in rows if str(row["sgg_code"]) == code]
        records.append(dict(region=code, plan="A",
            **{field: sum(row[field] for row in part) for field in MASS},
            **{field: sum(row[field] for row in part) / len(part) for field in RATE},
            evaluated_days=5, active_days=2, scheduled_days=3,
            weather_fallback_fraction=3 / 5, targeted=True))
    calculation = dict(input=draft, input_hash=fingerprint(draft), versions=versions, records=records)
    inputs = PlanningInputs(codes, versions, pd.DataFrame(), pd.DataFrame())
    monkeypatch.setattr(exporter, "simulate_project", lambda *a, **k: iter(chunks))
    return calculation, inputs, chunks


def test_batch_output_matches_scalar_csv_and_keeps_inputs_immutable(batch_case, tmp_path, monkeypatch):
    monkeypatch.setattr(exporter, "_CSV_BATCH_ROWS", 3)
    calculation, inputs, chunks = batch_case
    before = deepcopy(calculation)
    originals = [chunk.copy(deep=True) for chunk in chunks]
    names = {"01110": '지역,"이름"\r\n다음 줄', 11140: "정수 코드"}
    target = tmp_path / "daily.csv"
    result = exporter.export_daily_csv(calculation, inputs, target, names)
    expected = io.StringIO(newline="")
    writer = csv.DictWriter(expected, fieldnames=FIELDS)
    writer.writeheader()
    for chunk in chunks:
        for row in chunk.to_dict("records"):
            code = str(row["sgg_code"])
            writer.writerow(dict(region=code, region_name=names.get(code, names.get(row["sgg_code"])),
                plan="A", pollutant="NOx", date=row["date"].strftime("%Y-%m-%d"),
                **{field: row[field] for field in (*MASS, *RATE)}, evaluated_days=1,
                active_days=int(row["policy_active"]), scheduled_days=int(row["policy_scheduled"]),
                weather_fallback_fraction=row["weather_fallback"], targeted=row["targeted"],
                mass_unit="t", rate_unit="t/year equivalent", sign="alternative_minus_reference",
                input_hash=calculation["input_hash"], data_versions=json.dumps(inputs.versions,
                    sort_keys=True, separators=(",", ":"), ensure_ascii=False)))
    assert target.read_bytes() == expected.getvalue().encode("utf-8-sig")
    assert result["row_count"] == 10
    assert calculation == before
    for chunk, original in zip(chunks, originals):
        pd.testing.assert_frame_equal(chunk, original)


@pytest.mark.parametrize("field", [*MASS, *RATE, "weather_fallback_fraction"])
@pytest.mark.parametrize("year_index", [0, 1])
def test_one_missing_day_propagates_across_annual_chunks(batch_case, tmp_path, field, year_index):
    calculation, inputs, chunks = batch_case
    source = "weather_fallback" if field == "weather_fallback_fraction" else field
    chunk = chunks[year_index]
    chunk[source] = chunk[source].astype(object)
    index = chunk.index[chunk.sgg_code.eq("01110")][0]
    chunk.loc[index, source] = pd.NA
    calculation["records"][0][field] = None
    target = tmp_path / "daily.csv"
    exporter.export_daily_csv(calculation, inputs, target, {})
    with target.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert sum(row[field] == "" for row in rows) == 1
    assert all(row[field] != "" for row in rows if row["region"] == "11140")
    saved = target.read_bytes()
    calculation["records"][0][field] = 0.0
    with pytest.raises(ValueError, match="summary mismatch"):
        exporter.export_daily_csv(calculation, inputs, target, {})
    assert target.read_bytes() == saved
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("fault", ["duplicate_replacing_row", "intraday", "nat", "timezone",
                                 "empty", "extra_year", "missing_date_column"])
def test_malformed_chunk_never_replaces_destination(batch_case, tmp_path, fault):
    calculation, inputs, chunks = batch_case
    chunk = chunks[0]
    if fault == "duplicate_replacing_row":
        chunk.iloc[0] = chunk.iloc[1]
    elif fault == "intraday":
        chunk.loc[chunk.index[0], "date"] += pd.Timedelta(hours=1)
    elif fault == "nat":
        chunk.loc[chunk.index[0], "date"] = pd.NaT
    elif fault == "timezone":
        chunk["date"] = chunk.date.dt.tz_localize("Asia/Seoul")
    elif fault == "empty":
        chunks[0] = chunk.iloc[:0]
    elif fault == "extra_year":
        chunks.append(chunk.assign(date=chunk.date + pd.DateOffset(years=2)))
    else:
        chunks[0] = chunk.drop(columns="date")
    target = tmp_path / "daily.csv"
    target.write_bytes(b"previous validated export")
    with pytest.raises(ValueError):
        exporter.export_daily_csv(calculation, inputs, target, {})
    assert target.read_bytes() == b"previous validated export"
    assert list(tmp_path.iterdir()) == [target]
