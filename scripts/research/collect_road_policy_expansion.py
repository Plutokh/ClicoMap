"""Replay exact public requests from the reviewed catalog; never overwrite originals."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import collect_regional_roads as collector

ROOT=Path(__file__).resolve().parents[2]


def main():
    collector.RAW=ROOT/'clicomap/data/raw/road_policy_expansion_2026-10-22'
    entries=json.loads((ROOT/'data/road_policy_expansion/2026-10-22/source_catalog.json').read_text(encoding='utf-8'))
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[(e,pool.submit(collector.fetch,**e)) for e in entries]
        for entry,job in jobs:
            result=job.result()
            print(entry['name'],result['bytes'],result['sha256'])


if __name__=='__main__': main()
