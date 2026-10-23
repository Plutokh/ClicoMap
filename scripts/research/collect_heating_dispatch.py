"""Fetch only known public originals; never overwrite existing or changed source bytes."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT/'clicomap/data/raw/heating_dispatch_2026-10-24'
SOURCES = [
    ('kimm_p2h_2026.html','collection.json','https://www.ksesjournal.co.kr/articles/xml/OqP1/',
     'de61a5a67e1c20ae279b6c3ea513a42c49f5b85f90e77291157fe582d500f8fc'),
    ('kimm_p2h_2026.pdf','pdf-collection.json','https://www.ksesjournal.co.kr/articles/pdf/OqP1/kses-2026-046-02-1.pdf',
     'b95b533189dac0c23958dfec446bbc8af3d78fe8b2e27c199feaac5101d946f7'),
]


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    for name, receipt_name, url, digest in SOURCES:
        p = RAW/name
        if p.exists():
            if sha256(p.read_bytes()).hexdigest() != digest:
                raise ValueError('Existing original differs; preserve and review: '+name)
            print('원문 재사용: '+name)
            continue
        req = urllib.request.Request(url,headers={'User-Agent':'ClicoMap research/1.0'})
        with urllib.request.urlopen(req,timeout=40) as response:
            body = response.read(); final_url = response.url
        if sha256(body).hexdigest() != digest:
            raise ValueError('Live content differs from frozen version; new source review required: '+url)
        p.write_bytes(body)
        receipt = dict(id=name,path=p.relative_to(ROOT).as_posix(),url=url,final_url=final_url,
            bytes=len(body),sha256=digest,retrieved_at_utc=datetime.now(timezone.utc).isoformat())
        receipt_path = RAW/receipt_name
        if not receipt_path.exists():
            receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print('보존: '+name)


if __name__ == '__main__':
    main()
