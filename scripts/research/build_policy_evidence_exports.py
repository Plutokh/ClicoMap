"""Validate the hand-curated policy evidence catalog and rebuild portable exports.

No network access, model training, or application state changes. Run from any cwd.
The catalog records published findings; these checks do not reproduce their studies.
"""
from __future__ import annotations

from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "policy_evidence" / "2026-09-24"


def export_csv(name: str, rows: list[dict]) -> None:
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with (OUT / name).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    catalog = json.loads((OUT / "catalog.json").read_text(encoding="utf-8"))
    sources, cases, effects = (catalog[k] for k in ("sources", "cases", "effects"))
    errors: list[str] = []
    checks: list[str] = []
    def check(condition: bool, message: str) -> None:
        (checks if condition else errors).append(message)

    for name, rows, key in (("sources", sources, "source_id"), ("cases", cases, "case_id"),
                            ("effects", effects, "effect_id")):
        check(len({r[key] for r in rows}) == len(rows), f"{name}: unique {key}")
    source_map = {s["source_id"]: s for s in sources}
    case_map = {c["case_id"]: c for c in cases}
    check(all(urlsplit(s["url"]).scheme == "https" and not urlsplit(s["url"]).username
              for s in sources), "Sources use public HTTPS URLs without embedded credentials")
    check(all(not c["approved_for_model"] for c in cases), "All cases remain unapproved for model coefficients")
    check(all(e["case_id"] in case_map and e["source_id"] in source_map for e in effects),
          "All effects resolve to a case and a source")
    required = ("pollutant", "outcome_type", "unit", "effect_period", "reference", "spatial_scope",
                "estimate_type", "source_locator", "calibration_use", "transformation")
    check(all(all(e.get(f) for f in required) for e in effects), "Effect scope, method, unit, source locator complete")
    check(all(c["evaluation_period"] and c["dependency_group"] and c["limitations"] for c in cases),
          "Case periods, overlap groups and limitations complete")
    for e in effects:
        eid = e["effect_id"]
        for key in ("effect_value", "lower", "upper", "standard_error"):
            val = e.get(key)
            if val is not None and not (isinstance(val, (int, float)) and math.isfinite(val)):
                errors.append(f"{eid}: non-finite numeric field {key}")
        lo, hi, val = e["lower"], e["upper"], e["effect_value"]
        if (lo is None) != (hi is None):
            errors.append(f"{eid}: incomplete interval")
        if lo is not None and (lo > hi or (val is not None and not lo <= val <= hi)):
            errors.append(f"{eid}: invalid interval")
        if e["interval_type"] == "not_reported" and lo is not None:
            errors.append(f"{eid}: unlabeled interval")
        if val is None and e["unit"] != "qualitative" and e["statistic"] != "range":
            errors.append(f"{eid}: unexplained missing point estimate")
        if e["standard_error"] is not None and e["standard_error"] <= 0:
            errors.append(f"{eid}: nonpositive standard error")
        if e["outcome_type"] == "emissions" and e["unit"] not in ("t_over_period", "percent"):
            errors.append(f"{eid}: unexpected emissions unit")
        if e["unit"] == "t_over_period" and e["outcome_type"] != "emissions":
            errors.append(f"{eid}: mass recorded as concentration")
        if e["transformation"] == "post_value - baseline_value":
            if not math.isclose(val, e["post_value"] - e["baseline_value"], abs_tol=1e-9):
                errors.append(f"{eid}: subtraction mismatch")
    check(not errors, "Numeric types, intervals, null meanings and unit domains checked")

    # Independent published subtotals and edge cases, not generic row-count tests.
    published_totals = [84714, 94208, 106290, 105986, 108962]
    totals = [sum(-e["effect_value"] for e in effects
                  if e["case_id"] == f"KR-SM{i}" and e["source_id"] == "S01"
                  and e["outcome_type"] == "emissions") for i in range(1, 6)]
    check(totals == published_totals, "Five seasonal species subtotals match S01 published totals (not PM2.5 equivalents)")
    mexico = next(e for e in effects if e["case_id"] == "MX-SAT08" and e["pollutant"] == "PM2.5")
    check(mexico["effect_value"] == 0.027 and mexico["unit"] == "log_points"
          and mexico["standard_error"] == 0.025, "Mexico positive nonsignificant log estimate retained")
    california = next(e for e in effects if e["case_id"] == "US-CA-ZEV19")
    check(california["lower"] < 0 < california["upper"], "California primary NO2 CI includes zero")
    check(all(e["effect_value"] is None for e in effects if e["unit"] == "qualitative"),
          "Qualitative/no-detected-effect findings never filled with zero")
    for pollutant in ("PM2.5_primary", "SOx", "NOx", "VOCs"):
        check(len([e for e in effects if e["case_id"] == "KR-SM3"
                   and e["pollutant"] == pollutant and e["outcome_type"] == "emissions"]) == 2,
              f"KR-SM3 {pollutant}: two inventory versions preserved separately")
    check(all(e["estimate_type"] != "ex_ante_target" for e in effects), "No ex ante targets in results")
    used_sources = {e["source_id"] for e in effects}
    check(used_sources == set(source_map), "Every catalog source supports at least one extracted result")
    check({e["case_id"] for e in effects} == set(case_map), "Every case has an extracted finding")
    if errors:
        raise ValueError("\n".join(errors))

    export_csv("cases.csv", cases)
    export_csv("effects.csv", effects)
    export_csv("sources.csv", sources)
    joined = []
    for e in effects:
        case, source = case_map[e["case_id"]], source_map[e["source_id"]]
        joined.append({"case_name_ko": case["name_ko"], "country_or_region": case["country_or_region"],
                       "policy_family": case["policy_family"], "horizon": case["horizon"],
                       **e, "source_title": source["title"], "source_url": source["url"],
                       "case_limitations": case["limitations"]})
    export_csv("evidence_flat.csv", joined)
    # Verify the delivered CSV round trip, including Korean text and null fields.
    for filename, expected in (("cases.csv", len(cases)), ("effects.csv", len(effects)),
                               ("sources.csv", len(sources)), ("evidence_flat.csv", len(effects))):
        with (OUT / filename).open(encoding="utf-8-sig", newline="") as handle:
            readback = list(csv.DictReader(handle))
        if len(readback) != expected:
            raise ValueError(f"CSV row count mismatch: {filename}")
    check(True, "CSV UTF-8 BOM exports round-trip with expected row counts")
    result = {
        "status": "passed_catalog_checks_not_model_validation",
        "collected_on": catalog["collected_on"],
        "case_count": len(cases), "effect_count": len(effects), "source_count": len(sources),
        "country_or_region_count": len({c["country_or_region"] for c in cases}),
        "domestic_cases": sum(c["country_or_region"] == "대한민국" for c in cases),
        "dependency_group_count": len({c["dependency_group"] for c in cases}),
        "case_kind_counts": dict(Counter(c["case_kind"] for c in cases)),
        "outcome_type_counts": dict(Counter(e["outcome_type"] for e in effects)),
        "estimate_type_counts": dict(Counter(e["estimate_type"] for e in effects)),
        "null_point_estimates": sum(e["effect_value"] is None for e in effects),
        "checks": checks,
        "limitations": ["Source extraction was reviewed manually; original studies were not replicated.",
                        "This is a purposive evidence collection, not a systematic review or meta-analysis.",
                        "No case is approved as a ClicoMap response coefficient.",
                        "Study and policy overlap prohibits treating all rows as independent observations."],
    }
    (OUT / "validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    files = ["catalog.json", "cases.csv", "effects.csv", "sources.csv", "evidence_flat.csv", "validation.json"]
    manifest = {"schema_version": 1, "files": [
        {"name": f, "sha256": hashlib.sha256((OUT / f).read_bytes()).hexdigest()} for f in files]}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("checks", "limitations")}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
