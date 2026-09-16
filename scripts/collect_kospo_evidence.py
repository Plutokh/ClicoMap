"""Read-only public evidence snapshots; no API credentials or applications."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
import hashlib
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import requests
from html.parser import HTMLParser
from clicomap.pipeline.common import ROOT,DATA,write_json

OUT=DATA/'raw/policy_evidence_v1/kospo'


class Text(HTMLParser):
    def __init__(self):super().__init__();self.parts=[];self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ['script','style']:self.hidden+=1
    def handle_endtag(self,tag):
        if tag in ['script','style']:self.hidden=max(0,self.hidden-1)
    def handle_data(self,data):
        if not self.hidden and data.strip():self.parts.append(data.strip())


def collect(source):
    meta=OUT/(source['id']+'.source.json')
    if meta.exists():
        previous=json.loads(meta.read_text(encoding='utf-8'))
        if previous.get('downloaded'):return previous
        attempt=1
        while meta.with_name(f'{source["id"]}.attempt_{attempt}.json').exists():attempt+=1
        meta.with_name(f'{source["id"]}.attempt_{attempt}.json').write_text(meta.read_text(encoding='utf-8'),encoding='utf-8')
    record={**source,'retrieved_at_utc':datetime.now(timezone.utc).isoformat()}
    try:
        if 'www.kospo.co.kr/' in source['url']:
            # Windows Schannel negotiates this public server successfully; TLS verification stays on.
            response=subprocess.run(['curl.exe','--silent','--show-error','--fail','--location','--max-time','30',source['url']],capture_output=True,check=True)
            body=response.stdout
            record.update(transport='curl_schannel_verified',status_code=None)
        else:
            response=requests.get(source['url'],timeout=(8,25),headers={'User-Agent':'ClicoMap research source audit/1.0'})
            record.update(status_code=response.status_code,resolved_url=response.url,content_type=response.headers.get('Content-Type'),transport='requests_verified')
            response.raise_for_status();body=response.content
        suffix='.pdf' if body.startswith(b'%PDF') else '.html'
        path=OUT/(source['id']+suffix);path.write_bytes(body)
        record.update(local_file=str(path.relative_to(ROOT)),bytes=len(body),sha256=hashlib.sha256(body).hexdigest(),downloaded=True)
        if suffix=='.html':
            try:decoded=body.decode('utf-8')
            except UnicodeDecodeError:decoded=body.decode('cp949')
            parser=Text();parser.feed(decoded)
            (OUT/(source['id']+'.txt')).write_text('\n'.join(parser.parts),encoding='utf-8')
    except Exception as exc:record.update(downloaded=False,error_type=type(exc).__name__,error=str(exc))
    write_json(meta,record)
    return {k:record.get(k) for k in ['id','status_code','downloaded','bytes','error_type']}


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    sources=json.loads((ROOT/'examples/kospo_evidence_sources_v1.json').read_text(encoding='utf-8'))
    with ThreadPoolExecutor(max_workers=3) as pool:
        for r in pool.map(collect,sources):print(json.dumps(r),flush=True)


if __name__=='__main__':main()
