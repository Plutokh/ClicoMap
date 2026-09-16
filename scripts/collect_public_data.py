"""Download public source files without credentials; preserve bytes and provenance.

This collector does not modify the application's model or promote downloaded
files to training data. Use only published, unauthenticated download URLs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlparse
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "clicomap" / "data" / "raw" / "public_collection_2026-09-09"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="Relative destination, for example vehicles/source.csv")
    parser.add_argument("--destination", type=Path, default=DESTINATION,
                        help="Collection directory inside the project raw-data directory")
    parser.add_argument("url")
    parser.add_argument("--source-page", required=True)
    parser.add_argument("--kind", choices=["metadata", "data", "documentation"], required=True)
    parser.add_argument("--note", default="")
    parser.add_argument("--max-mib", type=int, default=40)
    parser.add_argument("--form", help="Published download form fields, URL-encoded; never credentials")
    parser.add_argument("--referer", help="Public landing page required by a download endpoint")
    args = parser.parse_args()
    destination = args.destination.resolve()
    if not destination.is_relative_to((ROOT / 'clicomap/data/raw').resolve()):
        parser.error("Collection directory must stay inside clicomap/data/raw")
    target = (destination / args.name).resolve()
    if not target.is_relative_to(destination) or target == destination:
        parser.error("Destination must be a file inside the collection directory")
    parsed = urlparse(args.url)
    if parsed.scheme != "https":
        parser.error("Only HTTPS public sources are supported")
    if any(key.lower() in {"servicekey", "authkey", "token", "apikey", "key"}
           for key, _ in parse_qsl(parsed.query) + parse_qsl(args.form or "")):
        parser.error("Do not put credentials in download URLs or provenance")
    if not 1 <= args.max_mib <= 200:
        parser.error("Download size limit must be 1..200 MiB")
    sidecar = target.with_name(target.name + ".source.json")
    if target.exists():
        if not sidecar.exists():
            raise RuntimeError("Existing file has no provenance; refusing to overwrite")
        existing = json.loads(sidecar.read_text(encoding="utf-8"))
        if existing["request_url"] != args.url or existing.get("form") != args.form:
            raise RuntimeError("Existing file belongs to another URL; refusing to overwrite")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        if digest != existing["sha256"]:
            raise RuntimeError("Existing source hash differs; refusing to overwrite")
        print(json.dumps({"status": "already_saved", "path": str(target), "bytes": target.stat().st_size}))
        return
    headers = {"User-Agent": "ClicoMap-public-data-research/1.0"}
    if args.referer:
        headers["Referer"] = args.referer
    request = Request(args.url, headers=headers, data=args.form.encode("ascii") if args.form else None)
    with urlopen(request, timeout=40) as response:
        limit = args.max_mib * 1024 * 1024
        body = response.read(limit + 1)
        if len(body) > limit:
            raise RuntimeError("Source exceeds the configured size limit; nothing saved")
        if not body:
            raise RuntimeError("Empty response; nothing saved")
        head = body.lstrip()[:100].lower()
        if args.kind == "data" and (b"<html" in head or b"<!doctype html" in head):
            raise RuntimeError("HTML response is not a data file; nothing saved")
        if target.suffix in {".xlsx", ".zip"} and not body.startswith(b"PK"):
            raise RuntimeError("Response is not an XLSX/ZIP container; nothing saved")
        if target.suffix == ".json" and args.kind == "data":
            json.loads(body)
        meta = {
            "request_url": args.url,
            "request_method": request.get_method(),
            "form": args.form,
            "resolved_url": response.url,
            "source_page": args.source_page,
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "http_status": response.status,
            "content_type": response.headers.get("Content-Type"),
            "last_modified": response.headers.get("Last-Modified"),
            "content_disposition": response.headers.get("Content-Disposition"),
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "kind": args.kind,
            "note": args.note,
            "training_ready": False,
        }
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(body)
    with sidecar.open("x", encoding="utf-8") as stream:
        json.dump(meta, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({"status": "saved", "path": str(target), "bytes": len(body), "sha256": meta["sha256"]}))


if __name__ == "__main__":
    main()
