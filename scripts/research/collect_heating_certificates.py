"""Verify frozen public sources; preserve changed responses as separate candidates."""
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import uuid

ROOT=Path(__file__).resolve().parents[2]


def main():
    manifest=json.loads((ROOT/'data/heating_certificates/2026-10-23-v2/source_manifest.json').read_text(encoding='utf-8'))
    rawroot=(ROOT/'clicomap/data/raw').resolve()
    temp=ROOT/'tmp/planning/heating_certificates/collection'
    for s in manifest['sources']:
        p=(ROOT/s['path']).resolve()
        if not p.is_relative_to(rawroot) or s['request_method']!='GET':
            raise ValueError('허용된 원문 경로·공개요청이 아닙니다.')
        if p.exists():
            if sha256(p.read_bytes()).hexdigest()!=s['sha256']:
                raise ValueError('보존 원문 해시 불일치: '+s['id'])
        else:
            import requests
            r=requests.get(s['url'],timeout=25);r.raise_for_status();body=r.content
            temp.mkdir(parents=True,exist_ok=True)
            candidate=temp/(uuid.uuid4().hex+'.candidate');candidate.write_bytes(body)
            if sha256(body).hexdigest()!=s['sha256'] or len(body)!=s['bytes']:
                raise ValueError('현재 공개원문이 달라 보존본을 복원하지 않았습니다: '+str(candidate))
            p.parent.mkdir(parents=True,exist_ok=True)
            with p.open('xb') as f:f.write(body)
            receipt=Path(str(p)+'.source.json')
            if not receipt.exists():
                with receipt.open('x',encoding='utf-8') as f:
                    json.dump(dict(url=s['url'],method='GET',request_json=None,sha256=s['sha256'],bytes=len(body),
                        retrieved_at_utc=s['retrieved_at_utc'],restoration=dict(fetched_at_utc=datetime.now(timezone.utc).isoformat(),
                        frozen_digest_matched=True,status_code=r.status_code)),f,ensure_ascii=False,indent=2)
        print('원문 SHA256 확인:',s['id'])


if __name__=='__main__':main()
