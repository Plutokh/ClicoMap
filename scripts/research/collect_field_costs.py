"""Verify frozen originals; collect only the exact documented public requests."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import uuid
import requests

ROOT=Path(__file__).resolve().parents[2]
manifest=json.loads((ROOT/'data/field_costs/2026-10-23/source_manifest.json').read_text(encoding='utf-8'))
temp=ROOT/'tmp/planning/field_costs/collection';temp.mkdir(parents=True,exist_ok=True)
allowed=(ROOT/'clicomap/data/raw').resolve()
for s in manifest['sources']:
    p=(ROOT/s['path']).resolve()
    if not p.is_relative_to(allowed):raise ValueError('Raw target outside workspace')
    if p.exists():
        if sha256(p.read_bytes()).hexdigest()!=s['sha256']:raise ValueError('Cached raw differs: '+s['id'])
        print('Verified cached original:',s['id']);continue
    method=s['request_method']
    if method=='POST':r=requests.post(s['url'],json=s['request_json'],timeout=25)
    elif method=='GET':r=requests.get(s['url'],timeout=25)
    else:raise ValueError('Unexpected request method')
    r.raise_for_status();b=r.content;candidate=temp/(uuid.uuid4().hex+'.candidate');candidate.write_bytes(b)
    if sha256(b).hexdigest()!=s['sha256']:raise ValueError('Live bytes changed; inspect '+str(candidate))
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('xb') as f:f.write(b)
    receipt=dict(s,status_code=r.status_code,content_type=r.headers.get('Content-Type'))
    with Path(str(p)+'.source.json').open('x',encoding='utf-8') as f:json.dump(receipt,f,ensure_ascii=False,indent=2)
print('All frozen public originals verified')
