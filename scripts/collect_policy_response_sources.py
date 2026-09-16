"""Snapshot explicitly listed public research sources; no authentication or messaging."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json,hashlib
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
import requests

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'clicomap/data/raw/policy_response_sources_v1'


def collect(source):
    OUT.mkdir(parents=True,exist_ok=True)
    meta=OUT/(source['id']+'.source.json')
    if meta.exists():return json.loads(meta.read_text(encoding='utf-8'))
    record={**source,'retrieved_at_utc':datetime.now(timezone.utc).isoformat(),'downloaded':False}
    try:
        r=requests.get(source['url'],timeout=(10,35),headers={'User-Agent':'ClicoMap public research data audit/1.0'})
        record.update(status_code=r.status_code,resolved_url=r.url,content_type=r.headers.get('Content-Type'))
        r.raise_for_status()
        path=OUT/(source['id']+'.'+source['suffix'])
        path.write_bytes(r.content)
        record.update(downloaded=True,local_file=str(path.relative_to(ROOT)),bytes=len(r.content),sha256=hashlib.sha256(r.content).hexdigest())
    except Exception as exc:record.update(error_type=type(exc).__name__,error=str(exc))
    meta.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    return record


def main():
    sources=json.loads((ROOT/'examples/policy_response_sources_v1.json').read_text(encoding='utf-8'))
    with ThreadPoolExecutor(max_workers=3) as pool:
        for r in pool.map(collect,sources):print(json.dumps({k:r.get(k) for k in ['id','downloaded','bytes','status_code','error_type']}),flush=True)


if __name__=='__main__':main()
