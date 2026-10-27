"""Acquire the exact reviewed public originals listed in the committed manifest."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import urllib.request

ROOT=Path(__file__).resolve().parents[2]
MANIFEST=ROOT/'data/road_dust/2026-10-24/source_manifest.json'


def main():
    manifest=json.loads(MANIFEST.read_text('utf-8'))
    for source in manifest['sources']:
        path=ROOT/source['path']
        if path.exists():
            if sha256(path.read_bytes()).hexdigest()!=source['sha256']:
                raise ValueError('Existing original differs; preserve: '+source['id'])
            print('재사용: '+source['id'])
            continue
        with urllib.request.urlopen(urllib.request.Request(source['url'],headers={'User-Agent':'ClicoMap research/1.0'}),timeout=40) as response:
            body=response.read();final_url=response.url
        if sha256(body).hexdigest()!=source['sha256']:
            raise ValueError('Live content differs; new review required: '+source['id'])
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(body)
        receipt=dict(source,retrieved_at_utc=datetime.now(timezone.utc).isoformat(),final_url=final_url)
        receipt_path=Path(str(path)+'.source.json')
        if not receipt_path.exists():
            receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print('보존: '+source['id'])


if __name__=='__main__':
    main()
