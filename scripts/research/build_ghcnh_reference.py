"""Offline, byte-preserving rebuild of the reviewed GHCNh station archive."""
from collections import Counter,defaultdict
from datetime import datetime
import argparse,csv,gzip,io,json,re,sys
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.planning.ghcnh_reference import CONTRACT,FIELDS,decode,fingerprint

FOLDER=Path('data/ghcnh_reference/2026-10-27')
INTAKE=ROOT/'tmp/planning/ghcnh_intake/2026-10-27'
OLD=ROOT/'tmp/planning/weather_station_intake'
STATIONS={'KSI0000RKSL':('서울','11','108','471080','RKSL'),
          'KSI0000RKTF':('대전','30','133','471330','RKTF')}


def encoded(value):return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()


def keep(path,body):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if path.read_bytes()!=body:raise ValueError('보존 대상의 바이트가 다릅니다: '+str(path))
    else:path.write_bytes(body)


def copy_file(output,origin,relative):
    chosen=origin if origin.exists() else ROOT/FOLDER/relative
    body=chosen.read_bytes();keep(output/relative,body)
    return dict(path=(FOLDER/relative).as_posix(),bytes=len(body),sha256=sha256(body).hexdigest())


def capture(output,origin,receipt,relative,source_id):
    info=copy_file(output,origin,relative)
    proof_file=copy_file(output,receipt,Path(str(relative)+'.source.json'))
    proof=json.loads((output/Path(str(relative)+'.source.json')).read_text('utf-8'))
    if proof['method']!='GET' or proof['status']!=200 or proof['sha256']!=info['sha256'] or proof['bytes']!=info['bytes'] or datetime.fromisoformat(proof['retrieved_at']).tzinfo is None:
        raise ValueError('실제 수집 기록·원문 바이트가 다릅니다.')
    if str(relative).endswith('.pdf') and not (output/relative).read_bytes().startswith(b'%PDF-'):raise ValueError('PDF 원문이 아닙니다.')
    return dict(id=source_id,**info,url=proof['url'],final_url=proof['final_url'],method='GET',status=200,
                retrieved_at=proof['retrieved_at'],receipt=proof_file)


class Rows(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.rows=[];self.row=None;self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=='tr':self.row=[]
        if tag in ('td','th'):self.cell=[]
    def handle_data(self,value):
        if self.cell is not None:self.cell.append(value)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None:
            if self.row is not None:self.row.append(re.sub(r'\s+',' ',' '.join(self.cell)).strip())
            self.cell=None
        if tag=='tr' and self.row is not None:self.rows.append(self.row);self.row=None


def build(output):
    output=Path(output).resolve()
    if not output.is_relative_to(ROOT):raise ValueError('출력은 저장소 작업 범위 안이어야 합니다.')
    definitions=[]
    for name in ('product.html','documentation.pdf','station-list.csv','columns.pdf','source-list.pdf','kma-133.html'):
        definitions.append(capture(output,INTAKE/name,INTAKE/(name+'.source.json'),Path('raw/definitions')/name,name.rsplit('.',1)[0]))
    for source_id,origin,receipt in [
        ('isd-history',OLD/'noaa_isd_history.csv',OLD/'noaa_isd_history.csv.source.json'),
        ('kma-current-instrument-heights',OLD/'station-metadata-2026-10-26/kma-current-instrument-heights.html',OLD/'station-metadata-2026-10-26/kma-current-instrument-heights.source.json'),
        ('kma-108',OLD/'station-metadata-2026-10-26/kma-108.html',OLD/'station-metadata-2026-10-26/kma-108.source.json'),
        ('kma-station-list',ROOT/'data/surface_reference/2026-10-26/raw/definitions/kma-station-list.pdf',ROOT/'data/surface_reference/2026-10-26/raw/definitions/kma-station-list.pdf.source.json'),
    ]:
        definitions.append(capture(output,origin,receipt,Path('raw/definitions')/(source_id+origin.suffix),source_id))
    definition_map={s['id']:s for s in definitions}
    inventory=list(csv.DictReader((output/'raw/definitions/station-list.csv').open(encoding='utf-8-sig',newline='')))
    legacy=list(csv.DictReader((output/'raw/definitions/isd-history.csv').open(encoding='utf-8-sig',newline='')))
    parser=Rows();parser.feed((output/'raw/definitions/kma-current-instrument-heights.html').read_text('utf-8'))
    if ['기압계','기온계','풍속계','강우계'] not in parser.rows:raise ValueError('장비표의 검토한 헤더가 다릅니다.')
    instrument_rows=parser.rows
    source_files=[];packets=[];profiles=[];station_sources={};columns_hash=None
    for station,(name,prefix,kma,usaf,icao) in STATIONS.items():
        entry=next(r for r in inventory if r['GHCN_ID']==station)
        old=next(r for r in legacy if r['USAF']==usaf and r['WBAN']=='99999')
        if entry['ISO_CODE']!='KR' or entry['ICAO']!=icao or old['ICAO']!=icao:raise ValueError('관측소 계열의 ICAO 대응이 다릅니다.')
        current=next(r for r in instrument_rows if r and r[0]==kma)
        if len(current)!=12 or current[3]!=name:raise ValueError('국내 현재 장비 행이 다릅니다.')
        portal_parser=Rows();portal_parser.feed((output/f'raw/definitions/kma-{kma}.html').read_text('utf-8'))
        portal_start=next(r[1] for r in portal_parser.rows if r and r[0]=='관측개시일')
        metadata=dict(ghcnh_inventory=entry,legacy_isd_inventory=old,kma_standard_id=kma,
            kma_current=dict(station_name=name,latitude=float(current[5]),longitude=float(current[6]),ground_elevation_m=float(current[7]),
                temperature_height_m=float(current[9]),wind_sensor_height_m=float(current[10]),raw_instrument_row=current,
                instrument_list_observation_start=current[2],portal_observation_start=portal_start,
                source_sha256=definition_map['kma-current-instrument-heights']['sha256']),
            identification_scope='station_family_via_ICAO_not_historical_sensor_equivalence',
            historical_sensor_validity_verified=False,wind_averaging_period_verified=False,
            metadata_start_dates_are_not_sensor_valid_from=True,
            kma_station_list_locator=dict(pdf_page_one_based=42,printed_page=20,table='3.1.4'))
        groups=defaultdict(list);annual=[];station_files=[];seen=set()
        for year in range(2019,2026):
            filename=f'{station}-{year}.psv'
            source=capture(output,INTAKE/filename,INTAKE/(filename+'.source.json'),Path('raw/archives')/filename,f'{station}-{year}')
            if source['url']!=f'https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year/{year}/psv/GHCNh_{station}_{year}.psv':raise ValueError('문서화된 연도별 자료 경로가 다릅니다.')
            counters={f:Counter() for f in FIELDS};reports={f:Counter() for f in FIELDS};off_clock=0;stamps=[];coords=Counter();previous=None
            with (output/'raw/archives'/filename).open(encoding='utf-8-sig',newline='') as stream:
                reader=csv.DictReader(stream,delimiter='|',strict=True)
                header=reader.fieldnames
                if len(header)!=329 or len(set(header))!=329:raise ValueError('후속 원문329열이 다릅니다.')
                current_hash=fingerprint(header)
                if columns_hash is not None and current_hash!=columns_hash:raise ValueError('연도별 원문 헤더가 다릅니다.')
                columns_hash=current_hash
                for record,row in enumerate(reader,2):
                    if None in row or any(v is None for v in row.values()):raise ValueError('후속 원문의 열 수가 다릅니다.')
                    stamp=datetime.strptime(row['DATE'],'%Y-%m-%dT%H:%M:%S')
                    if (row['STATION']!=station or stamp.year!=year or stamp.second or row['DATE'] in seen or
                        previous is not None and stamp<=previous or
                        [int(row[k]) for k in ('Year','Month','Day','Hour','Minute')]!=[stamp.year,stamp.month,stamp.day,stamp.hour,stamp.minute]):
                        raise ValueError('후속 원문의 고유 지점·시각·날짜 구성요소가 다릅니다.')
                    previous=stamp;seen.add(row['DATE']);stamps.append(row['DATE']);off_clock+=stamp.minute!=0
                    point=tuple(row[k] for k in ('LATITUDE','LONGITUDE','ELEVATION'));coords[point]+=1
                    if tuple(float(v) for v in point)!=(float(entry['LATITUDE']),float(entry['LONGITUDE']),float(entry['ELEVATION'])):raise ValueError('제품의 원문 좌표와 목록이 다릅니다.')
                    variables={}
                    for field,(_,_,raw_name,_) in FIELDS.items():
                        attributes=dict(raw=row[raw_name],**{key:row[raw_name+'_'+suffix] for key,suffix in [('qc','Quality_Code'),('measurement','Measurement_Code'),('source','Source_Code'),('source_station','Source_Station_ID'),('report','Report_Type')]})
                        parsed=decode(attributes,field,'ICAO-'+icao);counters[field][parsed['status']]+=1;reports[field][attributes['report']]+=1;variables[field]=attributes
                    groups[row['DATE'][:10]].append(dict(utc=row['DATE'],station=station,station_name=row['Station_name'],
                        latitude=point[0],longitude=point[1],elevation=point[2],source_id=source['id'],record=record,line_end=reader.line_num,variables=variables))
            profile=dict(year=year,station=station,rows=len(stamps),first=min(stamps),last=max(stamps),off_clock_rows=off_clock,
                coordinates=[dict(latitude=c[0],longitude=c[1],elevation=c[2],rows=n) for c,n in sorted(coords.items())],
                variables={f:dict(v) for f,v in counters.items()},report_types={f:dict(v) for f,v in reports.items()})
            annual.append(profile);profiles.append(profile);source_files.append(source);station_files.append(source)
        days=dict(sorted(groups.items()));body=encoded(dict(station=station,days=days));stream=io.BytesIO()
        with gzip.GzipFile(fileobj=stream,mode='wb',filename='',mtime=0) as writer:writer.write(body)
        payload=stream.getvalue();relative=Path('raw/panels')/(station+'.json.gz');keep(output/relative,payload)
        packet=dict(id=station,station=station,path=(FOLDER/relative).as_posix(),sha256=sha256(payload).hexdigest(),bytes=len(payload),rows=sum(p['rows'] for p in annual));packets.append(packet)
        station_sources[station]=dict(contract=CONTRACT,station=station,station_name=name,region_prefix=prefix,original_station_id='ICAO-'+icao,
            source_files=station_files,definitions=definitions,profiles=annual,station_metadata=metadata,columns_sha256=columns_hash,
            utc_day_sha256={d:fingerprint(g) for d,g in days.items()},packet_sha256=packet['sha256'],
            acquisition_note='실제 GET 원문을 보존한 별도 버전의 후속 보고입니다. 기존 ISD 원문을 유지하며 정책 수치의 자동 입력으로 사용하지 않습니다.',
            reviewed_definition_pages=dict(documentation=[6,7,12,13],source_list=[2]),admitted_scope='explicit_descriptive_reference_only')
    if sum(p['rows'] for p in profiles)!=127562:raise ValueError('검토한 원문 행수가 다릅니다.')
    validation=dict(version=1,contract=CONTRACT,source_files=source_files,definitions=definitions,packets=packets,profiles=profiles,
        total_raw_records=127562,unique_station_utc_keys=True,source_snapshot_sha256={s:fingerprint(v) for s,v in station_sources.items()},
        admitted_scope='explicit_descriptive_reference_only',automatic_numeric_policy_input=False,policy_effect_validated=False)
    keep(output/'validation.json',encoded(validation))
    manifest=dict(version=1,contract=CONTRACT,source_files=source_files,definitions=definitions,packets=packets,station_sources=station_sources,
        validation=dict(path=(FOLDER/'validation.json').as_posix(),sha256=sha256(encoded(validation)).hexdigest()))
    keep(output/'source_manifest.json',encoded(manifest))
    print(json.dumps(dict(records=127562,station_fingerprints=validation['source_snapshot_sha256'],
        manifest_sha256=sha256(encoded(manifest)).hexdigest(),validation_sha256=manifest['validation']['sha256'],packet_bytes=[p['bytes'] for p in packets])))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=ROOT/FOLDER);build(parser.parse_args().output)
