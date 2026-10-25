"""Freeze the public TOPIS January 2025 count workbook; reuse January 2024."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'data/traffic_history/2026-10-25'
RAW = OUT/'raw'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze(name, form, url):
    path = RAW/name
    receipt = path.with_suffix(path.suffix+'.source.json')
    spec = dict(id=path.stem, path=path.relative_to(ROOT).as_posix(), url=url, method='POST', form=form)
    if path.exists() or receipt.exists():
        old = json.loads(receipt.read_text('utf-8'))
        if any(old[k] != v for k,v in spec.items()) or sha(path) != old['sha256']:
            raise ValueError('Frozen source or request differs: '+name)
        return old
    response = requests.post(url, data=form, timeout=(10,45))
    response.raise_for_status()
    if not response.content:
        raise ValueError('Empty response')
    with path.open('xb') as stream:
        stream.write(response.content)
    spec.update(retrieved_at_utc=datetime.now(timezone.utc).isoformat(), status='downloaded',
                bytes=len(response.content), sha256=sha(path), resolved_url=response.url,
                content_type=response.headers.get('Content-Type'))
    receipt.write_text(json.dumps(spec,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
    return spec


def main():
    RAW.mkdir(parents=True,exist_ok=True)
    catalogue = freeze('topis_volume_2025_catalogue.json',
        dict(blbdDivCd='08',bdwrDivCd='2025',mainBdwrRowNum='12'),
        'https://topis.seoul.go.kr/refroom/selectRefRoomList.do')
    rows = json.loads((ROOT/catalogue['path']).read_bytes())['rows']
    selected = [r for r in rows if r['bdwrTtlNm']=='1월 서울시 교통량 조사자료' and r['bdwrDivCd']=='2025']
    if len(selected)!=1:
        raise ValueError('January 2025 public catalogue row is ambiguous')
    row = selected[0]
    workbook = freeze('topis_volume_202501.xlsx',
        {k:row[k] for k in ('apndFileNm','apndFilePathNm','bdwrSeq','blbdDivCd')},
        'https://topis.seoul.go.kr/downloadFileRefRoom.do')
    workbook.update(publication_date=row['createDate'][:10],catalogue_update_date=row['updateDate'][:10],
                    observation_month='2025-01',role='published_station_hourly_passages_not_vkt_or_compliance')
    previous = json.loads((ROOT/'data/road_expansion/2026-10-22/source_manifest.json').read_text('utf-8'))
    reused = [r for r in previous['sources'] if r['file']=='topis_volume_202401.xlsx']
    if len(reused)!=1 or sha(ROOT/reused[0]['path'])!=reused[0]['sha256']:
        raise ValueError('Reused January 2024 source cannot be verified')
    reused = dict(reused[0],id='topis_volume_202401',observation_month='2024-01',reused=True,
                  role='published_station_hourly_passages_not_vkt_or_compliance')
    payload = dict(version=1,sources=[catalogue,workbook,reused],
        note='Downloaded bytes and exact public requests. Body/schema review is separate in validation.json. January 2024 is reused without a new freshness claim.')
    (OUT/'source_manifest.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
    print(json.dumps([dict(id=s['id'],bytes=s['bytes'],sha256=s['sha256']) for s in payload['sources']],indent=2))


if __name__=='__main__':
    main()
