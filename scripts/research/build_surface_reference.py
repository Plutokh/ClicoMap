"""Rebuild the reviewed station-reference archive from preserved public inputs.

No network, model training, policy calculation, or source-file rewriting.
"""
from collections import Counter,defaultdict
from datetime import datetime
import argparse,csv,gzip,io,json,math
from pathlib import Path
from hashlib import sha256
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.planning.surface_reference import CONTRACT,decode,fingerprint

FOLDER=Path('data/surface_reference/2026-10-26')
INTAKE=ROOT/'tmp/planning/weather_station_intake'
EXTRA=ROOT/'tmp/planning/surface_reference/intake'
STATIONS={'47108099999':('서울','108','47108','11'),'47159099999':('부산','159','47159','26')}


def encoded(value):return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()


def keep(path,body):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if path.read_bytes()!=body:raise ValueError('보존 대상의 바이트가 다릅니다: '+str(path))
    else:path.write_bytes(body)


def archive_file(output,origin,relative):
    fallback=ROOT/FOLDER/relative
    chosen=origin if origin.exists() else fallback
    body=chosen.read_bytes();keep(output/relative,body)
    return dict(path=(FOLDER/relative).as_posix(),bytes=len(body),sha256=sha256(body).hexdigest())


def source_file(output,origin,receipt,relative,source_id):
    file=archive_file(output,origin,relative)
    proof_file=archive_file(output,receipt,Path(str(relative)+'.source.json'))
    proof=json.loads((output/Path(str(relative)+'.source.json')).read_text('utf-8'))
    if proof['sha256']!=file['sha256'] or proof['bytes']!=file['bytes'] or proof['status']!=200 or proof['method']!='GET':
        raise ValueError('원 수집 영수증과 바이트가 다릅니다.')
    stamp=datetime.fromisoformat(proof['retrieved_at'])
    if stamp.tzinfo is None:raise ValueError('원 수집 UTC시각이 없습니다.')
    return dict(id=source_id,**file,url=proof['url'],final_url=proof['final_url'],method='GET',status=200,
                retrieved_at=proof['retrieved_at'],receipt=proof_file)


def build(output):
    output=Path(output).resolve()
    if not output.is_relative_to(ROOT):raise ValueError('출력은 저장소 작업 범위 안이어야 합니다.')
    definitions=[]
    docs=[('isd-format',INTAKE/'definitions/isd-format-document.pdf',INTAKE/'definitions/isd-format-document.pdf.source.json'),
          ('isd-history',INTAKE/'noaa_isd_history.csv',INTAKE/'noaa_isd_history.csv.source.json'),
          ('noaa-migration',INTAKE/'noaa_service_migration.html',INTAKE/'noaa_service_migration.html.source.json'),
          ('kma-asos-description',INTAKE/'kma_asos_description.html',INTAKE/'kma_asos_description.html.source.json'),
          ('kma-station-list',EXTRA/'kma-forecast-verification-2024.pdf',EXTRA/'kma-forecast-verification-2024.pdf.source.json')]
    for source_id,name in [('busan-institution-history','busan-institution-history'),('busan-site-history','busan-observatory-history'),('seoul-site-history','seoul-observatory-history')]:
        parent=INTAKE/'site-history-2026-10-26';docs.append((source_id,parent/(name+'.html'),parent/(name+'.source.json')))
    for source_id in ('kma-108','kma-159','kma-current-instrument-heights'):
        parent=INTAKE/'station-metadata-2026-10-26';docs.append((source_id,parent/(source_id+'.html'),parent/(source_id+'.source.json')))
    for source_id,origin,receipt in docs:
        definitions.append(source_file(output,origin,receipt,Path('raw/definitions')/(source_id+origin.suffix),source_id))
    dependencies=[]
    for source_id,origin in [('station-list-page',EXTRA/'kma-station-list-page.txt'),
          ('current-parameters',INTAKE/'station-metadata-2026-10-26/reviewed-current-parameters.json')]:
        dependencies.append(dict(id=source_id,**archive_file(output,origin,Path('raw/derived')/(source_id+origin.suffix))))
    text=(output/'raw/derived/station-list-page.txt').read_text('utf-8')
    if '서울(47108)' not in text or '부산(47159)' not in text or 'ASOS 75' not in text:raise ValueError('검토한 ASOS 지점 표가 다릅니다.')
    current=json.loads((output/'raw/derived/current-parameters.json').read_text('utf-8'))
    source_files=[];station_sources={};packets=[];profiles=[]
    for station,(name,kma,wmo,prefix) in STATIONS.items():
        by_day=defaultdict(list);station_files=[];annual=[]
        for year in range(2019,2026):
            filename=f'{year}-{station}.csv'
            origin=INTAKE/(station+'.csv') if year==2023 else INTAKE/'historical'/filename
            receipt=origin.with_name(origin.name+'.source.json')
            source=source_file(output,origin,receipt,Path('raw/archives')/filename,str(year)+'-'+station)
            if source['url']!=f'https://noaa-global-hourly-pds.s3.amazonaws.com/{year}/{station}.csv':raise ValueError('보관 CSV 주소가 다릅니다.')
            counts={field:Counter() for field in ('temperature_c','wind_speed_ms')};coords=Counter();previous=None;off_grid=0;n=0
            with (output/'raw/archives'/filename).open(encoding='utf-8-sig',newline='') as stream:
                reader=csv.DictReader(stream,strict=True)
                for record,row in enumerate(reader,2):
                    when=datetime.strptime(row['DATE'],'%Y-%m-%dT%H:%M:%S')
                    if (row['STATION']!=station or when.year!=year or when.minute or when.second or
                        (previous is not None and when<=previous) or row['REPORT_TYPE']!='FM-12' or row['SOURCE']!='4'):
                        raise ValueError('관측소·원문 시각·중복·보고 유형이 다릅니다.')
                    previous=when;n+=1;off_grid+=when.hour%3!=0
                    for field,key in [('temperature_c','TMP'),('wind_speed_ms','WND')]:counts[field][decode(row[key],field)['status']]+=1
                    point=tuple(row[k] for k in ('LATITUDE','LONGITUDE','ELEVATION'))
                    if any(not math.isfinite(float(x)) for x in point):raise ValueError('지상 좌표가 유한하지 않습니다.')
                    coords[point]+=1
                    by_day[row['DATE'][:10]].append(dict(utc=row['DATE'],source_id=source['id'],record=record,line_end=reader.line_num,
                        tmp=row['TMP'],wnd=row['WND'],latitude=row['LATITUDE'],longitude=row['LONGITUDE'],elevation=row['ELEVATION'],
                        report_type=row['REPORT_TYPE'],source_flag=row['SOURCE'],quality_control=row['QUALITY_CONTROL']))
            profile=dict(year=year,station=station,rows=n,first=min(d for d in by_day if d.startswith(str(year))),
                last=max(d for d in by_day if d.startswith(str(year))),off_three_hour_grid=off_grid,
                coordinates=[dict(latitude=c[0],longitude=c[1],elevation=c[2],rows=n) for c,n in sorted(coords.items())],
                variables={f:dict(v) for f,v in counts.items()})
            annual.append(profile);profiles.append(profile);station_files.append(source);source_files.append(source)
        days=dict(sorted(by_day.items()));payload=encoded(dict(station=station,days=days))
        stream=io.BytesIO()
        with gzip.GzipFile(fileobj=stream,mode='wb',filename='',mtime=0) as writer:writer.write(payload)
        body=stream.getvalue();relative=Path('raw/panels')/(station+'.json.gz');keep(output/relative,body)
        packet=dict(id=station,station=station,path=(FOLDER/relative).as_posix(),sha256=sha256(body).hexdigest(),bytes=len(body),rows=sum(p['rows'] for p in annual))
        packets.append(packet)
        metadata=next(r for r in current if r['station_id']==kma)
        source=dict(contract=CONTRACT,station=station,station_name=name,region_prefix=prefix,source_files=station_files,
            definitions=definitions,dependencies=dependencies,profiles=annual,utc_day_sha256={d:fingerprint(g) for d,g in days.items()},
            packet_sha256=packet['sha256'],station_metadata=dict(kma_standard_id=kma,kma_document_station_code=wmo,
                identification_scope='named_station_family_not_historical_sensor_equivalence',current_parameters=metadata,
                historical_sensor_validity_verified=False,wind_averaging_period_verified=False,
                station_list_locator=dict(pdf_page_one_based=42,printed_page=20,table='3.1.4')),
            acquisition_note='기존 공개 보관 CSV와 실제 수집 영수증을 재사용했습니다.2025년은8월24일까지의 부분 보관이며 현재 관측 공급망이 아닙니다. CSV 열 매핑 도움말의 별도 확보는 남아 있어 ISD 순서 정의·원 토큰·같은 제공자의 API 대조를 근거로 한 제한된 지상 참고입니다.')
        station_sources[station]=source
    if sum(p['rows'] for p in profiles)!=84916:raise ValueError('검토한 원문 레코드 수가 다릅니다.')
    validation=dict(version=1,contract=CONTRACT,source_files=source_files,definitions=definitions,dependencies=dependencies,
        packets=packets,profiles=profiles,total_raw_records=84916,unique_station_utc_keys=True,
        source_snapshot_sha256={s:fingerprint(v) for s,v in station_sources.items()},
        admitted_scope='descriptive_historical_station_reference_only',automatic_numeric_policy_input=False,
        policy_effect_validated=False,forecast_or_health_validation=False)
    keep(output/'validation.json',encoded(validation))
    manifest=dict(version=1,contract=CONTRACT,source_files=source_files,definitions=definitions,dependencies=dependencies,
        packets=packets,station_sources=station_sources,validation=dict(path=(FOLDER/'validation.json').as_posix(),sha256=sha256(encoded(validation)).hexdigest()))
    keep(output/'source_manifest.json',encoded(manifest))
    print(json.dumps(dict(records=84916,station_fingerprints=validation['source_snapshot_sha256'],
        manifest_sha256=sha256(encoded(manifest)).hexdigest(),validation_sha256=manifest['validation']['sha256'],packet_bytes=[p['bytes'] for p in packets])))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=ROOT/FOLDER)
    build(parser.parse_args().output)
