"""Reuse reviewed originals; support importing the publisher's free browser PDF download."""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import urllib.request

ROOT=Path(__file__).resolve().parents[2]
MANIFEST=ROOT/'data/voc/2026-10-24/source_manifest.json'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seoul-pdf',type=Path,help='발행기관 무료 원문 다운로드로 받은113쪽 PDF 경로')
    args=parser.parse_args()
    for source in json.loads(MANIFEST.read_text('utf-8'))['sources']:
        path=ROOT/source['path']
        if path.exists():
            if sha256(path.read_bytes()).hexdigest()!=source['sha256']:raise ValueError('Existing original differs; preserve: '+source['id'])
            print('재사용: '+source['id']);continue
        if source['id']=='seoul_voc_2026.pdf':
            if args.seoul_pdf is None:raise ValueError('서울연구원 원문은 KISS의 발행기관 무료 다운로드 버튼으로 받은 뒤 --seoul-pdf 경로를 지정하세요. 게시물 HTML을 PDF로 저장하지 않습니다.')
            body=args.seoul_pdf.read_bytes();method='import verified publisher-authorized free browser download'
        else:
            with urllib.request.urlopen(source['url'],timeout=40) as response:body=response.read()
            method='GET official reviewed file URL, default certificate validation'
        if not body.startswith(b'%PDF-') or sha256(body).hexdigest()!=source['sha256']:
            raise ValueError('Original differs or is not PDF; new review required: '+source['id'])
        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(body)
        receipt=Path(str(path)+'.source.json')
        if not receipt.exists():receipt.write_text(json.dumps(dict(source,retrieved_at_utc=datetime.now(timezone.utc).isoformat(),retrieval_method=method),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print('보존: '+source['id'])


if __name__=='__main__':main()
