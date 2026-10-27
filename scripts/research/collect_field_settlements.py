"""Verify originals; never overwrite a changed public source or frozen evidence."""
from hashlib import sha256
from datetime import datetime, timezone
import json
from pathlib import Path
import uuid

ROOT = Path(__file__).resolve().parents[2]


def main():
    manifest = json.loads((ROOT / 'data/field_settlements/2026-10-23/source_manifest.json').read_text(encoding='utf-8'))
    rawroot = (ROOT / 'clicomap/data/raw').resolve()
    temp = ROOT / 'tmp/planning/field_settlements/collection'
    temp.mkdir(parents=True, exist_ok=True)
    for s in manifest['sources']:
        p = (ROOT / s['path']).resolve()
        if not p.is_relative_to(rawroot):
            raise ValueError('원문 경로 범위 오류')
        if p.exists():
            if sha256(p.read_bytes()).hexdigest() != s['sha256']:
                raise ValueError('보존 원문 해시 불일치: '+s['id'])
        else:
            import requests
            if s['request_method'] == 'POST':
                r = requests.post(s['url'], json=s['request_json'], timeout=25)
            elif s['request_method'] == 'GET':
                r = requests.get(s['url'], timeout=25)
            else:
                raise ValueError('공개 요청 방식 오류')
            r.raise_for_status(); body = r.content
            candidate = temp / (uuid.uuid4().hex+'.candidate')
            candidate.write_bytes(body)
            if sha256(body).hexdigest() != s['sha256']:
                raise ValueError('현재 원문 변경. 보존본을 덮어쓰지 않고 검토: '+str(candidate))
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open('xb') as f:
                f.write(body)
            receipt_path = Path(str(p)+'.source.json')
            if not receipt_path.exists():
                receipt = dict(url=s['url'], method=s['request_method'], request_json=s.get('request_json'),
                    sha256=s['sha256'], bytes=len(body), retrieved_at_utc=s['retrieved_at_utc'],
                    restoration=dict(fetched_at_utc=datetime.now(timezone.utc).isoformat(),
                        status_code=r.status_code, frozen_digest_matched=True,
                        note='취득시각은 동결 manifest의 원래 기록이며 이번 재수집 시각과 구분함'))
                with receipt_path.open('x',encoding='utf-8') as f:
                    json.dump(receipt,f,ensure_ascii=False,indent=2)
        print('Verified original:', s['id'])
    print('Verified public originals:', len(manifest['sources']))


if __name__ == '__main__':
    main()
