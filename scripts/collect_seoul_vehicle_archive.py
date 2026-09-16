"""Collect published Seoul vehicle files for the 2018-2025 research period.

Uses only download IDs present in a saved official catalogue, never guesses IDs.
Run without --download to review the bounded selection. Original files remain raw.
"""
from __future__ import annotations

import argparse
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
import sys

from collect_public_data import DESTINATION


SOURCE = "https://data.seoul.go.kr/dataList/OA-15640/F/1/datasetView.do?tab=F"
DOWNLOAD = "https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?useCache=false"


class Catalogue(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag != "span" or "title" not in attrs:
            return
        match = re.fullmatch(r"javascript:downloadFile\('(\d+)'\);", attrs.get("onclick", ""))
        if match:
            self.files[match[1]] = attrs["title"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    catalogue = Catalogue()
    catalogue.feed((DESTINATION / "evidence/seoul_vehicle_archive.html").read_text(encoding="utf-8"))
    selected = []
    for seq, title in catalogue.files.items():
        # 2026 is outside the agreed modelling period; PDF is not a data table.
        if "26년" in title or title.lower().endswith(".pdf") or seq == "5":
            continue
        extension = Path(title).suffix.lower()
        if extension not in {".xlsx", ".csv", ".zip"}:
            continue
        name = "seoul_202512.xlsx" if seq == "44" else f"seoul_archive_seq_{seq}{extension}"
        selected.append((seq, title, name))
    if len(selected) > 40:
        raise RuntimeError("Catalogue changed materially; review the selection before collecting")
    failures = []
    for seq, title, name in selected:
        print(seq, title, flush=True)
        if args.download:
            result = subprocess.run([
                sys.executable, "-X", "utf8", str(Path(__file__).with_name("collect_public_data.py")),
                f"vehicles/{name}", DOWNLOAD, "--source-page", SOURCE, "--kind", "data",
                "--form", f"infId=OA-15640&seq={seq}&seqNo=&infSeq=1",
                "--referer", "https://data.seoul.go.kr/", "--max-mib", "20",
                "--note", f"Official catalogue filename: {title}. Raw source; month, units, totals and geographic coverage must be audited before modelling.",
            ], check=False)
            if result.returncode:
                failures.append(seq)
    print(f"Selected {len(selected)} files; failed IDs: {failures}")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
