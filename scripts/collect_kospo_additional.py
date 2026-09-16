"""Separate v2 public-source snapshots; never invent or disclose API credentials."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
import subprocess
import hashlib
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
from scripts import collect_kospo_evidence as collector

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'clicomap/data/raw/policy_evidence_v2/kospo'


def collect(source):
    if 'air.kospo.co.kr/' in source['url']:
        name=source.get('local_filename') or ('air_kospo_curl.html' if source['id']=='air_kospo' else source['id']+'.html')
        meta=OUT/('air_kospo_curl.source.json' if source['id']=='air_kospo' else name+'.source.json')
        if meta.exists():return json.loads(meta.read_text(encoding='utf-8'))
        r={**source,'retrieved_at_utc':datetime.now(timezone.utc).isoformat(),'transport':'curl_schannel_verified'}
        try:
            result=subprocess.run(['curl.exe','--silent','--show-error','--fail','--location','--max-time','25',source['url']],capture_output=True,check=True)
            path=OUT/name;path.write_bytes(result.stdout)
            r.update(downloaded=True,bytes=len(result.stdout),sha256=hashlib.sha256(result.stdout).hexdigest(),local_file=str(path.relative_to(ROOT)))
        except subprocess.CalledProcessError as e:r.update(downloaded=False,error_type='curl_error',error=e.stderr.decode('utf-8',errors='replace'))
        meta.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8')
        return r
    result=collector.collect(source)
    if source['kind']=='csv' and result.get('downloaded'):
        meta=OUT/(source['id']+'.source.json');r=json.loads(meta.read_text(encoding='utf-8'))
        old=ROOT/r['local_file'];target=OUT/(source['id']+'.csv')
        if old!=target:
            target.write_bytes(old.read_bytes());r['local_file']=str(target.relative_to(ROOT))
            meta.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8')
    return result


def main():
    collector.OUT=OUT
    OUT.mkdir(parents=True,exist_ok=True)
    sources=json.loads((ROOT/'examples/kospo_additional_sources_v2.json').read_text(encoding='utf-8'))
    # A recorded authentication failure is evidence, not a reason to retry without credentials.
    sources=[s for s in sources if not ((s['kind']=='access_probe' or s['id']=='sustainability_26') and (OUT/(s['id']+'.source.json')).exists())]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for r in pool.map(collect,sources):
            print(json.dumps({k:r.get(k) for k in ['id','downloaded','bytes','error_type','status_code']}),flush=True)


if __name__=='__main__':main()
