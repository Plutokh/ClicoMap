"""Re-fetch explicitly reviewed public originals, using exclusive cached receipts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from collect_regional_roads import fetch
import collect_regional_roads

collect_regional_roads.RAW = Path(__file__).resolve().parents[2]/'clicomap/data/raw/matched_policy_cases_2026-10-23'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--manifest',type=Path,default=Path('data/matched_policy_cases/2026-10-23/source_manifest.json'))
    args=parser.parse_args()
    manifest=json.loads(args.manifest.read_text(encoding='utf-8'))
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[(r['name'],pool.submit(fetch,r['name'],r['url'],source_page=r['source_page'])) for r in manifest['sources']]
        for name,job in jobs:
            try: print(json.dumps(job.result(),ensure_ascii=False))
            except Exception as exc: print(json.dumps(dict(name=name,error=str(exc)),ensure_ascii=False))


if __name__=='__main__':main()
