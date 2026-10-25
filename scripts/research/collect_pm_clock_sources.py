"""Freeze actual public measurement guidance and reuse the existing PM byte versions."""
from pathlib import Path
from datetime import datetime,timezone
from html.parser import HTMLParser
import argparse,json,re,sys
import requests

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.data_access.pm_clock import FOLDER,DATASETS,HTTP_SOURCES,DEPENDENCIES,GUIDELINE_SHA,ACQUISITION_NOTE,PUBLICATION_NOTE
from clicomap.data_access.replay_predictions import digest


def save(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if path.read_bytes()!=raw:raise ValueError('보관된 원문을 다른 바이트로 덮어쓸 수 없습니다: '+str(path))
    else:path.write_bytes(raw)


def json_bytes(value):return (json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')


class _Text(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.parts=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in {'script','style'}:self.skip+=1
    def handle_endtag(self,tag):
        if tag in {'script','style'}:self.skip=max(0,self.skip-1)
    def handle_data(self,text):
        if not self.skip:self.parts.append(text)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--guideline-file',type=Path);parser.add_argument('--guideline-receipt',type=Path)
    args=parser.parse_args()
    if bool(args.guideline_file)!=bool(args.guideline_receipt):raise ValueError('재사용할 PDF와 실제 수집 기록을 함께 지정하세요.')
    manifest_path=ROOT/FOLDER/'source_manifest.json'
    if manifest_path.exists():
        old=json.loads(manifest_path.read_text('utf-8'))
        for source in old['sources']:
            p=ROOT/source['path']
            if not p.exists() or digest(p)!=source['sha256'] or p.stat().st_size!=source['bytes']:
                raise ValueError('동결 묶음이 불완전합니다. 같은 버전 원문을 준비한 뒤 재검수하세요: '+str(p))
        print('기존 동결 PM 원문 묶음을 검증했습니다. 재수집·메타데이터 덮어쓰기는 하지 않았습니다.');return
    sources=[]
    for key,known in DATASETS.items():
        p=ROOT/known['path']
        if digest(p)!=known['sha256'] or p.stat().st_size!=known['bytes']:raise ValueError('기존 PM 원문의 버전이 다릅니다.')
        sources.append(dict(id=key,**known,acquisition='preexisting_local_archive',request=None,retrieved_at=None,
            source_landing_hint=HTTP_SOURCES['airkorea_landing'][1],
            note='기존 월별 처리 메타데이터와 지문이 일치함. 최초 수집 요청·수집 시각과 현재 공개 파일의 동일성은 별도 미확인.'))
    for key,(relative,url) in HTTP_SOURCES.items():
        target=ROOT/relative;receipt_path=target.with_name(target.name+'.source.json')
        if target.exists() or receipt_path.exists():
            if not target.exists() or not receipt_path.exists():raise ValueError('수집 중인 원문과 즉시 저장한 출처 기록을 함께 확인하세요.')
            previous=json.loads(receipt_path.read_text('utf-8'))
            if previous.get('url')!=url or previous.get('sha256')!=digest(target) or previous.get('bytes')!=target.stat().st_size:
                raise ValueError('부분 수집 기록이 원문과 다릅니다.')
            sources.append(previous);continue
        if key=='guideline_2024' and args.guideline_file:
            raw=args.guideline_file.read_bytes();receipt=json.loads(args.guideline_receipt.read_text('utf-8-sig'))
            if (receipt.get('url')!=url or receipt.get('method')!='GET' or receipt.get('status')!=200 or
                receipt.get('sha256')!=GUIDELINE_SHA or digest(args.guideline_file)!=GUIDELINE_SHA or receipt.get('bytes')!=len(raw) or
                not receipt.get('retrieved_at')):raise ValueError('실제 수집한 지침 PDF의 출처 기록이 다릅니다.')
            metadata={k:receipt.get(k) for k in ('url','method','retrieved_at','final_url','status','content_type','etag','last_modified')}
        else:
            response=requests.get(url,timeout=60);response.raise_for_status();raw=response.content
            metadata=dict(url=url,method='GET',retrieved_at=datetime.now(timezone.utc).isoformat(),final_url=response.url,
                status=response.status_code,content_type=response.headers.get('Content-Type'),etag=response.headers.get('ETag'),last_modified=response.headers.get('Last-Modified'))
        if key=='guideline_2024' and (not raw.startswith(b'%PDF') or __import__('hashlib').sha256(raw).hexdigest()!=GUIDELINE_SHA):
            raise ValueError('검토한2024년 지침 PDF 바이트가 다릅니다.')
        save(ROOT/relative,raw)
        captured=dict(id=key,path=relative.as_posix(),bytes=len(raw),sha256=digest(ROOT/relative),acquisition='actual_http_download',**metadata)
        save(receipt_path,json_bytes(captured));sources.append(captured)
    dependencies=[dict(id=k,path=p.as_posix(),bytes=(ROOT/p).stat().st_size,sha256=digest(ROOT/p)) for k,p in DEPENDENCIES.items()]
    manifest=dict(version=1,review_recorded_on='2026-10-26',hourly_data_new_download=False,sources=sources,dependencies=dependencies,
        acquisition_note=ACQUISITION_NOTE,publication_note=PUBLICATION_NOTE)
    # Verify this qualification on the actual captured page, not a search snippet.
    body=(ROOT/HTTP_SOURCES['airkorea_landing'][0]).read_bytes()
    encoding=re.search(rb'charset=[\"\']?([\w-]+)',body[:5000],re.I)
    reader=_Text();reader.feed(body.decode(encoding[1].decode('ascii') if encoding else 'utf-8'))
    text=' '.join(reader.parts)
    if not all(term in text for term in ('2025','연간자료','변경')) or '2025년*' not in re.sub(r'\s+','',text):
        raise ValueError('공개자료 버전 안내를 실제 본문에서 확인하세요.')
    save(manifest_path,json_bytes(manifest));print(json.dumps(dict(sources=len(sources),dependencies=len(dependencies),hourly_data_new_download=False),ensure_ascii=False))


if __name__=='__main__':main()
