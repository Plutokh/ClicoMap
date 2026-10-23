"""Restore only identical public sources; changed candidates never replace originals."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import uuid

ROOT = Path(__file__).resolve().parents[2]


def main():
    sources = json.loads((ROOT/'data/boiler_load/2026-10-23/source_manifest.json').read_text(encoding='utf-8'))['sources']
    rawroot = (ROOT/'clicomap/data/raw').resolve()
    temp = ROOT/'tmp/planning/boiler_load/collection'
    for s in sources:
        p = (ROOT/s['path']).resolve()
        if not p.is_relative_to(rawroot) or s['request_method'] != 'GET':
            raise ValueError('허용된 원문 경로·공개 요청 방식이 아닙니다.')
        if p.exists():
            if sha256(p.read_bytes()).hexdigest() != s['sha256']:
                raise ValueError('보존 원문 해시 불일치: '+s['id'])
        else:
            import requests
            response = requests.get(s['url'], timeout=25)
            response.raise_for_status()
            body = response.content
            temp.mkdir(parents=True, exist_ok=True)
            candidate = temp/(uuid.uuid4().hex+'.candidate')
            candidate.write_bytes(body)
            if sha256(body).hexdigest() != s['sha256'] or len(body) != s['bytes']:
                raise ValueError('현재 원문이 달라 검토가 필요합니다: '+str(candidate))
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open('xb') as f:
                f.write(body)
            rp = Path(str(p)+'.source.json')
            if not rp.exists():
                with rp.open('x', encoding='utf-8') as f:
                    json.dump(dict(url=s['url'],method='GET',request_json=None,sha256=s['sha256'],bytes=len(body),
                        retrieved_at_utc=s['retrieved_at_utc'],restoration=dict(fetched_at_utc=datetime.now(timezone.utc).isoformat(),
                        status_code=response.status_code,frozen_digest_matched=True)),f,ensure_ascii=False,indent=2)
        print('원문 SHA256 확인:', s['id'])


if __name__ == '__main__':
    main()
