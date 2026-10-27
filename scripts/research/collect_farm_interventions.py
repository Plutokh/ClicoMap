"""Verify or restore exact frozen public originals; never overwrite a changed source."""
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import uuid

ROOT=Path(__file__).resolve().parents[2]


def main():
    manifest=json.loads((ROOT/'data/farm_interventions/2026-10-24/source_manifest.json').read_text(encoding='utf-8'))
    for s in manifest['sources']:
        p=(ROOT/s['path']).resolve()
        if not p.is_relative_to((ROOT/'clicomap/data/raw').resolve()):raise ValueError('원문 경로 오류')
        if p.exists():
            if sha256(p.read_bytes()).hexdigest()!=s['sha256']:raise ValueError('보존 원문 불일치: '+s['id'])
        else:
            import requests
            r=requests.get(s['url'],timeout=25);r.raise_for_status()
            folder=ROOT/'tmp/planning/farm_interventions/collection';folder.mkdir(parents=True,exist_ok=True)
            candidate=folder/(uuid.uuid4().hex+'.candidate');candidate.write_bytes(r.content)
            if sha256(r.content).hexdigest()!=s['sha256'] or len(r.content)!=s['bytes']:
                raise ValueError('현재 원문이 달라 후보로 보존했습니다: '+str(candidate))
            p.parent.mkdir(parents=True,exist_ok=True)
            with p.open('xb') as f:f.write(r.content)
            receipt=Path(str(p)+'.source.json')
            if not receipt.exists():
                with receipt.open('x',encoding='utf-8') as f:json.dump(dict(s,restored_at_utc=datetime.now(timezone.utc).isoformat()),f,ensure_ascii=False,indent=2)
        print('원문 SHA256 확인:',s['id'])


if __name__=='__main__':main()
