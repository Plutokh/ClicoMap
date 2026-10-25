"""Freeze public TOPIS January link-speed workbooks without changing prior sources."""
from datetime import datetime,timezone
from pathlib import Path
import hashlib,json
import requests

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/traffic_speed/2026-10-25'
RAW=OUT/'raw'


def freeze(name,form,url):
    path=RAW/name;receipt=path.with_suffix(path.suffix+'.source.json')
    spec=dict(id=path.stem,path=path.relative_to(ROOT).as_posix(),url=url,method='POST',form=form)
    if path.exists() or receipt.exists():
        old=json.loads(receipt.read_text('utf-8'))
        if any(old[k]!=v for k,v in spec.items()) or hashlib.sha256(path.read_bytes()).hexdigest()!=old['sha256']:
            raise ValueError('Frozen speed source/request differs: '+name)
        return old
    response=requests.post(url,data=form,timeout=(10,45));response.raise_for_status()
    body=response.content
    if not body:raise ValueError('Empty speed response')
    with path.open('xb') as stream:stream.write(body)
    spec.update(status='downloaded',retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
        resolved_url=response.url,bytes=len(body),sha256=hashlib.sha256(body).hexdigest(),
        content_type=response.headers.get('Content-Type'))
    receipt.write_text(json.dumps(spec,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
    return spec


def main():
    RAW.mkdir(parents=True,exist_ok=True);sources=[]
    for year in (2025,2024):
        catalogue=freeze(f'topis_speed_{year}_catalogue.json',
            dict(blbdDivCd='06',bdwrDivCd=str(year),mainBdwrRowNum='12'),
            'https://topis.seoul.go.kr/refroom/selectRefRoomList.do')
        rows=json.loads((ROOT/catalogue['path']).read_bytes())['rows']
        selected=[r for r in rows if r['bdwrDivCd']==str(year) and r['bdwrTtlNm']=='1월 서울시 차량통행속도']
        if len(selected)!=1:raise ValueError('January speed catalogue is ambiguous')
        row=selected[0]
        workbook=freeze(f'topis_speed_{year}01.xlsx',
            {key:row[key] for key in ('apndFileNm','apndFilePathNm','bdwrSeq','blbdDivCd')},
            'https://topis.seoul.go.kr/downloadFileRefRoom.do')
        workbook.update(publication_date=row['createDate'][:10],catalogue_update_date=row['updateDate'][:10],
            observation_month=f'{year}-01',role='published_link_hourly_speed_not_fleet_vkt_distribution')
        sources.extend([catalogue,workbook]);print(workbook['id'],workbook['bytes'],workbook['sha256'],flush=True)
    payload=dict(version=1,sources=sources,note='Preserved public bytes and exact requests; worksheet/hour/unit/sampling review is required before model use.')
    (OUT/'source_manifest.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')


if __name__=='__main__':main()
