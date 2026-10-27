"""Freeze official vehicle-case sources without overwriting prior evidence.

Run from the repository root. Network is opt-in; cached files are hash checked.
Raw downloads remain local; the source receipt is safe to version separately.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

import requests


ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "data/vehicle_policy_cases/2026-10-22"
RAW = ROOT / "clicomap/data/raw/vehicle_cases_2026-10-22"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect(spec, allow_network=False):
    target = RAW / spec["filename"]
    result = {k: v for k, v in spec.items() if k not in ("filename", "reuse_path", "expected_sha256")}
    result["path"] = target.relative_to(ROOT).as_posix()
    result["checked_at_utc"] = datetime.now(timezone.utc).isoformat()
    try:
        if target.exists():
            result["acquisition"] = "cached"
        elif spec.get("reuse_path"):
            original = ROOT / spec["reuse_path"]
            if sha256(original) != spec["expected_sha256"]:
                raise ValueError("Prior evidence hash mismatch; original was not changed")
            shutil.copyfile(original, target)
            result["acquisition"] = "reused"
        else:
            if not allow_network:
                raise ValueError("Source not cached; rerun with --fetch")
            response = requests.get(spec["url"], timeout=(10, 40))
            response.raise_for_status()
            content = response.content
            if spec["filename"].endswith(".pdf") and not content.startswith(b"%PDF"):
                raise ValueError("Expected a PDF; received another content type")
            if spec["filename"].endswith(".html"):
                body = content.decode(response.apparent_encoding or "utf-8", errors="replace")
                if spec["required_marker"] not in body:
                    raise ValueError("Expected official article marker missing")
            with target.open("xb") as stream:
                stream.write(content)
            result.update(acquisition="downloaded", final_url=response.url,
                          retrieved_at_utc=datetime.now(timezone.utc).isoformat())
        digest = sha256(target)
        if spec.get("expected_sha256") and digest != spec["expected_sha256"]:
            raise ValueError("Cached evidence hash mismatch")
        sidecar = target.with_suffix(target.suffix + ".source.json")
        if sidecar.exists():
            previous = json.loads(sidecar.read_text(encoding="utf-8"))
            if previous["sha256"] != digest:
                raise ValueError("Frozen source changed since acquisition")
            result.update({k: previous[k] for k in ("retrieved_at_utc", "final_url") if k in previous})
        result.update(status="available", sha256=digest, bytes=target.stat().st_size)
        if spec.get("reuse_path"):
            result.update(original_path=spec["reuse_path"],
                          original_retrieved_on=spec["original_retrieved_on"])
        if not sidecar.exists():
            sidecar.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, requests.RequestException) as error:
        result.update(status="unavailable", error=str(error))
    return result


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    specs = json.loads((BUNDLE / "source_catalog.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(lambda spec: collect(spec, args.fetch), specs))
    receipt = {"version": 1, "sources": results,
               "note": "Frozen originals are local and ignored by Git. Reused files retain their original retrieval date. An available source is not a validated policy effect."}
    (BUNDLE / "source_manifest.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for row in results:
        print(row["id"], row["status"], row.get("acquisition", ""), row.get("bytes", ""), row.get("error", ""))


if __name__ == "__main__":
    main()
