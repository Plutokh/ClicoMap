"""Archive current official activity catalogue/method context without overwriting old sources."""
from datetime import datetime,timezone
from pathlib import Path
import argparse
import hashlib
import json
import requests
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/vehicle_activity/2026-10-25'
RAW=OUT/'raw'


class CatalogueParser(HTMLParser):
    def __init__(self):
        super().__init__();self.options={};self.current=None;self.option=None
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='select':self.current=attrs.get('id',attrs.get('name',''));self.options[self.current]=[]
        elif tag=='option' and self.current is not None:self.option=[attrs.get('value'),'']
    def handle_data(self,value):
        if self.option is not None:self.option[1]+=value
    def handle_endtag(self,tag):
        if tag=='option' and self.option is not None:
            self.option[1]=self.option[1].strip();self.options[self.current].append(self.option);self.option=None
        elif tag=='select':self.current=None


def freeze(name,url,form=None):
    path=RAW/name;receipt=path.with_suffix(path.suffix+'.source.json')
    spec=dict(id=path.stem,path=path.relative_to(ROOT).as_posix(),url=url,method='GET' if form is None else 'POST',form=form)
    if path.exists() or receipt.exists():
        old=json.loads(receipt.read_text('utf-8'))
        if (any(old[k]!=v for k,v in spec.items()) or hashlib.sha256(path.read_bytes()).hexdigest()!=old['sha256'] or
                path.stat().st_size!=old['bytes']):raise ValueError('Frozen activity source/request differs: '+name)
        return old
    response=requests.get(url,timeout=(10,45)) if form is None else requests.post(url,data=form,timeout=(10,45))
    response.raise_for_status();body=response.content
    if not body:raise ValueError('Empty activity source')
    with path.open('xb') as stream:stream.write(body)
    spec.update(status='downloaded',retrieved_at_utc=datetime.now(timezone.utc).isoformat(),resolved_url=response.url,
        sha256=hashlib.sha256(body).hexdigest(),bytes=len(body),content_type=response.headers.get('Content-Type'))
    receipt.write_text(json.dumps(spec,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
    return spec


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--catalogues-only',action='store_true');args=parser.parse_args()
    RAW.mkdir(parents=True,exist_ok=True);sources=[];catalogues={}
    for identity,url in [('size_catalogue','https://tmacs.kotsa.or.kr/web/TG/TG200/TG2200/Tg1700_01.jsp?mid=S3079'),
        ('fuel_catalogue','https://tmacs.kotsa.or.kr/web/TG/TG200/TG2200/Tg1700_02.jsp?mid=S3080')]:
        s=freeze(identity+'.html',url);sources.append(s)
        catalogue=CatalogueParser();catalogue.feed((ROOT/s['path']).read_text('utf-8'))
        catalogues[identity]=catalogue
        print(identity,json.dumps(catalogue.options,ensure_ascii=False),flush=True)
    if not args.catalogues_only:
        for identity,catalogue in catalogues.items():
            if ['2025','2025년'] not in catalogue.options['year']:
                raise ValueError('2025 is not advertised')
            name=identity.split('_')[0]
            if name=='fuel':
                sources.append(freeze('fuel_layout.xml','https://tmacs.kotsa.or.kr/web/TG/TG200/TG2100/LayOut/Tg1700_02_LayOutXml.jsp?width=75'))
            # 2025+ has no annual total: follow the observed changeYear() restriction.
            gubun='Tg1700_01' if name=='size' else 'Tg1700_03'
            for use,tag in [('전체','all'),('사업용','business'),('비사업용','private')]:
                s=freeze(f'{name}_daily_2025_{tag}.json','https://tmacs.kotsa.or.kr/web/TG/TG200/TG2200/Tg2119_AJAX.jsp',
                    dict(gubun=gubun,year='2025',carUse=use))
                s.update(observation_year=2025,use=use,dimension='type_size' if name=='size' else 'fuel',unit='km/vehicle/day',
                    evidence_stage='published_measurement_summary_after_2025_method_break',annual_total_available=False)
                sources.append(s)
                body=json.loads((ROOT/s['path']).read_text('utf-8'))
                print(s['id'],s['bytes'],type(body).__name__,list(body)[:3] if isinstance(body,dict) else len(body),flush=True)
        (OUT/'source_manifest.json').write_text(json.dumps(dict(version=1,sources=sources),ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
    (OUT/'catalogue_manifest.json').write_text(json.dumps(dict(version=1,sources=sources),ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')


if __name__=='__main__':main()
