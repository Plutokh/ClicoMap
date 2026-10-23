"""Re-fetch the seven reviewed public documents without replacing cached bytes."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import collect_regional_roads as collector

ROOT=Path(__file__).resolve().parents[2]


def main():
    collector.RAW=ROOT/'clicomap/data/raw/power_boundary_2026-10-23'
    manifest=json.loads((ROOT/'data/power_boundary/2026-10-23/source_manifest.json').read_text(encoding='utf-8'))
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[(r['name'],pool.submit(collector.fetch,r['name'],r['url'],source_page=r['source_page'])) for r in manifest['sources']]
        for name,job in jobs:
            try:print(json.dumps(job.result(),ensure_ascii=False))
            except Exception as exc:print(json.dumps(dict(name=name,error=str(exc)),ensure_ascii=False))


if __name__=='__main__':main()
