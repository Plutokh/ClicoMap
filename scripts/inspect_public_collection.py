"""Audit public sources without editing, deduplicating or filling them.

Requires pandas/openpyxl. --write-report saves derived JSON, not model inputs.
ZIP workbooks are inspected in memory and never extracted or executed.
"""
from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZipFile

import pandas as pd

from collect_public_data import DESTINATION


SEOUL_DISTRICTS = set("종로구 중구 용산구 성동구 광진구 동대문구 중랑구 성북구 강북구 도봉구 노원구 은평구 서대문구 마포구 양천구 강서구 구로구 금천구 영등포구 동작구 관악구 서초구 강남구 송파구 강동구".split())


def inspect_csv(path):
    for encoding in ("utf-8-sig", "cp949"):
        try:
            frame = pd.read_csv(path, encoding=encoding, dtype=str, keep_default_na=False)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError(f"Unsupported encoding: {path.name}")
    stripped = frame.apply(lambda col: col.str.strip())
    result = {
        "rows": len(frame), "columns": frame.columns.tolist(), "encoding": encoding,
        "exact_duplicate_rows": int(frame.duplicated().sum()),
        "blank_rows": int(stripped.eq("").all(axis=1).sum()),
        "blank_cells_by_column": stripped.eq("").sum().astype(int).to_dict(),
        "head": frame.head(2).to_dict(orient="records"),
        "first_columns_distinct": {col: {"count": int(frame[col].nunique()), "sample": frame[col].unique()[:25].tolist()} for col in frame.columns[:4]},
    }
    for column in ("년월", "배출년월", "연도"):
        if column in frame:
            values = sorted(stripped.loc[stripped[column].ne(""), column].unique())
            result["period"] = {"column": column, "first": values[0], "last": values[-1], "count": len(values)}
    keys = {
        "kospo_emissions_2010_2025.csv": ["사업장명", "호기", "년월"],
        "ewp_emissions_to_2025.csv": ["발전소명", "호기", "배출년월"],
        "seoul_archive_seq_8.csv": ["년월", "시군구별", "연료별", "용도별"],
    }.get(path.name)
    if keys:
        result["duplicate_entity_month_keys"] = int(frame.duplicated(keys).sum())
    if path.name == "seoul_archive_seq_8.csv":
        result["districts_per_month"] = frame.groupby("년월")["시군구별"].nunique().astype(int).to_dict()
    if path.name == "kospo_emissions_2010_2025.csv":
        counts = stripped.iloc[:, 3:].apply(pd.to_numeric)
        result["rows_in_2018_2025"] = int(stripped["년월"].between("2018-01", "2025-12").sum())
        result["zero_values_by_pollutant"] = counts.eq(0).sum().astype(int).to_dict()
        result["negative_values_by_pollutant"] = counts.lt(0).sum().astype(int).to_dict()
    if path.name == "gyeongnam_ev_to_2024.csv":
        years = pd.to_numeric(stripped.iloc[:, 0], errors="coerce")
        valid = years.between(2011, 2024)
        counts = stripped.loc[valid].iloc[:, 1:].apply(lambda col: pd.to_numeric(col, errors="coerce"))
        result["annual_counts"] = {
            "years": years[valid].astype(int).tolist(), "district_columns": counts.columns.tolist(),
            "non_numeric_or_blank_cells": int(counts.isna().sum().sum()),
            "annual_sums_available_values": dict(zip(years[valid].astype(int).astype(str), counts.sum(axis=1).tolist())),
        }
    if path.name == "chungbuk_ev_public.csv":
        counts = stripped.iloc[:, 2:].apply(pd.to_numeric)
        result["reported_total_sum"] = int(counts.iloc[:, 0].sum())
        result["electric_motorcycles_sum"] = int(counts.iloc[:, -1].sum())
        result["total_vs_four_vehicle_classes_mismatch_rows"] = int(counts.iloc[:, 0].ne(counts.iloc[:, 1:].sum(axis=1)).sum())
    return result


def inspect_workbook(data):
    results = []
    with pd.ExcelFile(data, engine="openpyxl") as book:
        for name in book.sheet_names:
            frame = pd.read_excel(book, sheet_name=name, header=None, dtype=str, keep_default_na=False)
            found = set(value.strip().removeprefix("서울특별시 ") for value in frame.to_numpy().flat) & SEOUL_DISTRICTS
            headers = frame.head(10).values.tolist()
            periods = []
            for row in headers:
                if any("통계기준월" in cell for cell in row):
                    periods.extend(cell.strip() for cell in row if re.fullmatch(r"20\d{2}(?:[.\-/]\d{1,2}|\d{2})", cell.strip()))
            result = {
                "sheet": name, "rows_including_headers": len(frame), "column_count": len(frame.columns),
                "explicit_statistical_months": periods, "seoul_district_count": len(found),
                "missing_seoul_district_labels": sorted(SEOUL_DISTRICTS - found),
                "header_rows": headers,
            }
            # Report-layout cross-check: sum detail rows, never sum subtotals twice.
            for row_index, row in enumerate(headers):
                normalized = [re.sub(r"\s+", "", cell) for cell in row]
                fields = ["용도별", "승용", "승합", "화물", "특수", "계"]
                if all(field in normalized for field in fields):
                    indices = [normalized.index(field) for field in fields]
                    detail = frame[frame.iloc[:, indices[0]].str.strip().isin(["사업용", "비사업용"])]
                    counts = detail.iloc[:, indices[1:]].apply(lambda col: pd.to_numeric(col.str.replace(",", "", regex=False), errors="coerce"))
                    total = pd.to_numeric(frame.iloc[row_index + 1, indices[-1]].replace(",", ""), errors="coerce")
                    result["totals_check"] = {
                        "detail_rows": len(detail), "missing_numeric_detail_cells": int(counts.isna().sum().sum()),
                        "detail_total_sum_available_values": float(counts.iloc[:, -1].sum()),
                        "reported_city_total": None if pd.isna(total) else float(total),
                        "matches_city_total": None if pd.isna(total) else bool(counts.iloc[:, -1].sum() == total),
                        "complete_rows_vehicle_class_mismatch": int((counts.iloc[:, :-1].sum(axis=1) != counts.iloc[:, -1])[counts.notna().all(axis=1)].sum()),
                    }
                    break
                if "연월" in normalized and "사용본거지시군구" in normalized:
                    month_col = normalized.index("연월")
                    result["tabular_months"] = sorted(frame.iloc[row_index + 1:, month_col].unique().tolist())
            results.append(result)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-report", action="store_true")
    args = parser.parse_args()
    report = {"collection": DESTINATION.name, "training_ready": False, "files": [], "errors": []}
    for sidecar in sorted(DESTINATION.glob("*/*.source.json")):
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
        path = sidecar.with_name(sidecar.name.removesuffix(".source.json"))
        record = {"path": str(path.relative_to(DESTINATION)).replace("\\", "/"), "source": meta}
        record["hash_matches"] = hashlib.sha256(path.read_bytes()).hexdigest() == meta["sha256"]
        if not record["hash_matches"]:
            report["errors"].append(f"Hash mismatch: {path.name}")
        try:
            if meta["kind"] == "data":
                if path.suffix == ".csv":
                    record["inspection"] = inspect_csv(path)
                elif path.suffix == ".xlsx":
                    record["workbooks"] = inspect_workbook(path)
                elif path.suffix == ".zip":
                    with ZipFile(path) as archive:
                        if len(archive.infolist()) > 200 or sum(i.file_size for i in archive.infolist()) > 100 * 1024 * 1024:
                            raise ValueError("Archive exceeds inspection limits")
                        record["archive_members"] = []
                        for member in archive.infolist():
                            if member.is_dir():
                                continue
                            label = member.filename
                            if not member.flag_bits & 0x800:
                                try:
                                    label = label.encode("cp437").decode("cp949")
                                except (UnicodeEncodeError, UnicodeDecodeError):
                                    pass
                            info = {"name": label, "bytes": member.file_size}
                            if member.filename.lower().endswith(".xlsx"):
                                info["workbooks"] = inspect_workbook(BytesIO(archive.read(member)))
                            else:
                                info["inspection_status"] = "unsupported_member_type_not_parsed"
                            record["archive_members"].append(info)
                elif path.suffix == ".json":
                    weather = json.loads(path.read_text(encoding="utf-8"))
                    record["weather_metadata"] = {key: val for key, val in weather.items() if key != "hourly"}
                    record["hourly_columns"] = {
                        key: {"rows": len(values), "nulls": sum(val is None for val in values), "first": values[:1], "last": values[-1:]}
                        for key, values in weather["hourly"].items()
                    }
        except Exception as error:
            record["inspection_error"] = f"{type(error).__name__}: {error}"
            report["errors"].append(f"{path.name}: {record['inspection_error']}")
        report["files"].append(record)
        print(record["path"], "hash_ok", record["hash_matches"], record.get("inspection_error", ""), flush=True)
    data = [item for item in report["files"] if item["source"]["kind"] == "data"]
    report["summary"] = {
        "source_file_count": len(report["files"]), "data_file_count": len(data),
        "data_bytes": sum(item["source"]["bytes"] for item in data),
        "all_source_hashes_match": all(item["hash_matches"] for item in report["files"]),
    }
    sheets = [sheet for item in data for sheet in item.get("workbooks", [])]
    sheets += [sheet for item in data for member in item.get("archive_members", []) for sheet in member.get("workbooks", [])]
    checked = [sheet for sheet in sheets if "totals_check" in sheet]
    report["summary"]["seoul_workbook_statistical_months"] = sorted({month.replace(".", "") for sheet in sheets for month in sheet["explicit_statistical_months"]})
    report["summary"]["seoul_workbook_totals_checks"] = len(checked)
    report["summary"]["seoul_workbook_totals_mismatches"] = sum(sheet["totals_check"]["matches_city_total"] is not True for sheet in checked)
    if args.write_report:
        output = DESTINATION / "collection_audit.json"
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("AUDIT", str(output))
    print(json.dumps({"summary": report["summary"], "errors": report["errors"]}, ensure_ascii=False))
    if report["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
