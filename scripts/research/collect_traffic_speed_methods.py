"""Preserve the official method context separately from monthly observations."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import requests

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/traffic_speed/2026-10-25'
SOURCES=[('seoul_2025_annual_method','https://www.seoul.go.kr/news/news_report.do?nttNo=453910','2026-03-12'),
         ('seoul_speed_portal','https://data.seoul.go.kr/dataList/OA-22817/L/1/datasetView.do',None)]


def main():
    records=[]
    for identity,url,published in SOURCES:
        path=OUT/'raw'/f'{identity}.html';receipt=path.with_suffix('.source.json')
        if path.exists():
            source=json.loads(receipt.read_text('utf-8'))
            if (source['url']!=url or hashlib.sha256(path.read_bytes()).hexdigest()!=source['sha256'] or
                    path.stat().st_size!=source['bytes']):raise ValueError('Frozen method source differs')
        else:
            response=requests.get(url,timeout=(10,45));response.raise_for_status()
            path.write_bytes(response.content)
            source=dict(id=identity,url=url,path=path.relative_to(ROOT).as_posix(),method='GET',
                publication_date=published,retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
                bytes=len(response.content),sha256=hashlib.sha256(response.content).hexdigest(),
                role='general_method_context_not_monthly_link_sampling_validation')
            receipt.write_text(json.dumps(source,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
        records.append(source)
        print(identity,source['bytes'],source['sha256'],flush=True)
    (OUT/'method_sources.json').write_text(json.dumps(dict(version=1,sources=records),ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')


if __name__=='__main__':main()
