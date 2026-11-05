"""Bounded calendar-registered09KST forecast snapshots for a PM model experiment."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timedelta,timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research import collect_gfs_forecast_case as old
from scripts.research.collect_gfs_seasonal_inputs import scoped_case,one_range
from clicomap.research_validation.gfs_forecast_inputs import FIELDS,admitted_value,validate_grib_message,validate_range

DIRECTORY=ROOT/'data/gfs_fusion_inputs/2026-11-05';EXPERIMENT=ROOT/'data/weather_fusion/2026-11-05/protocol.json'
BASE='https://noaa-gfs-bdp-pds.s3.amazonaws.com/'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8',newline='\n') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.write('\n')


def register():
    e=read(EXPERIMENT);reference=read(ROOT/'data/gfs_seasonal_inputs/2026-11-05/protocol.json')
    dates=sorted({d for days in e['splits'].values() for d in days})
    p=dict(version='gfs_fusion_snapshots_v1',experiment_protocol_sha256=digest(EXPERIMENT),dates=dates,
        registered_at=datetime.now(timezone.utc).isoformat(),point=reference['point'],fields=FIELDS,
        grids={key:dict(spacing=value,hours=[18],role='09KSTsnapshot only; not a daily mean') for key,value in e['forecast_input']['resolutions'].items()},
        budgets=e['nwp_collection'],no_model_fit=True,no_model_promotion=True,source_kind='archived_forecast',
        old_collector_sha256=digest(Path(old.__file__)),range_io_sha256=digest(ROOT/'scripts/research/collect_gfs_seasonal_inputs.py'),
        clock_contract_sha256=digest(ROOT/'clicomap/research_validation/gfs_forecast_inputs.py'))
    save(DIRECTORY/'protocol.json',p)
    definitions=DIRECTORY/'definitions';definitions.mkdir(exist_ok=True)
    with (definitions/'inventory-producer-v1.py').open('xb') as f:f.write(Path(old.__file__).read_bytes())
    for stamp in dates:
        day=date.fromisoformat(stamp);origin=datetime.combine(day-timedelta(days=1),datetime.min.time(),tzinfo=timezone.utc)+timedelta(hours=6)
        case=dict(version='gfs_fusion_snapshot_case_v1',target_date_kst=stamp,origin_utc=origin.isoformat(),prediction_cutoff_utc=(origin+timedelta(hours=9)).isoformat(),
            point=p['point'],fields=FIELDS,grids=p['grids'],budgets=dict(total_grib_bytes=p['budgets']['case_grib_bytes'],message_bytes=p['budgets']['message_bytes'],metadata_response_bytes=p['budgets']['metadata_response_bytes']))
        save(DIRECTORY/'cases'/stamp/'protocol.json',case)
    print('Registered',len(dates),'forecast snapshot dates',flush=True)


def protocol():
    p=read(DIRECTORY/'protocol.json')
    if (p['experiment_protocol_sha256']!=digest(EXPERIMENT) or p['old_collector_sha256']!=digest(Path(old.__file__)) or
        p['range_io_sha256']!=digest(ROOT/'scripts/research/collect_gfs_seasonal_inputs.py') or p['clock_contract_sha256']!=digest(ROOT/'clicomap/research_validation/gfs_forecast_inputs.py')):
        raise ValueError('Registered experiment or source contracts changed')
    return p


def metadata():
    p=protocol();jobs=[]
    for stamp in p['dates']:
        directory=DIRECTORY/'cases'/stamp
        for resolution,hour,key in old.objects(read(directory/'protocol.json')):
            stem=f'{resolution}-f{hour:03d}';jobs.extend([(BASE+'?list-type=2&prefix='+key+'&max-keys=5',directory/'metadata'/(stem+'.xml')),(BASE+key+'.idx',directory/'metadata'/(stem+'.idx'))])
    with scoped_case(DIRECTORY),ThreadPoolExecutor(max_workers=p['budgets']['workers']) as pool:
        for i,_ in enumerate(pool.map(lambda args:old.fetch_metadata(*args),jobs),1):
            if i%40==0:print('Metadata',i,'/',len(jobs),flush=True)


def plan():
    p=protocol();cases=[]
    if (DIRECTORY/'plan.json').exists():raise FileExistsError('Preserve registered byte plan')
    for stamp in p['dates']:
        directory=DIRECTORY/'cases'/stamp
        with scoped_case(directory):item=old.planned()
        path=directory/'plan.json'
        if path.exists():
            if read(path)!=item:raise ValueError('Existing case byte plan differs')
        else:save(path,item)
        cases.append(dict(date=stamp,plan_sha256=digest(path),jobs=len(item['jobs']),grib_bytes=item['total_grib_bytes']))
    total=sum(c['grib_bytes'] for c in cases)
    if total>p['budgets']['total_grib_bytes']:raise ValueError('Planned snapshot bytes exceed registered total cap')
    save(DIRECTORY/'plan.json',dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),cases=cases,total_grib_bytes=total,producer_sha256=digest(Path(__file__))))
    with (DIRECTORY/'definitions/collection-producer-v1.py').open('xb') as f:f.write(Path(__file__).read_bytes())
    print('Planned',sum(c['jobs'] for c in cases),'messages,',total,'bytes',flush=True)


def checked_jobs():
    p=protocol();frozen=read(DIRECTORY/'plan.json');jobs=[]
    if frozen['protocol_sha256']!=digest(DIRECTORY/'protocol.json') or digest(DIRECTORY/'definitions/collection-producer-v1.py')!=frozen['producer_sha256']:raise ValueError('Root byte-plan source changed')
    for c in frozen['cases']:
        directory=DIRECTORY/'cases'/c['date']
        if digest(directory/'plan.json')!=c['plan_sha256']:raise ValueError('Case byte plan changed')
        with scoped_case(directory):now=old.planned()
        if now!=read(directory/'plan.json') or len(now['jobs'])!=c['jobs'] or now['total_grib_bytes']!=c['grib_bytes']:raise ValueError('Inventory/object source replay differs')
        jobs.extend((directory,job) for job in now['jobs'])
    if sum(j['bytes'] for _,j in jobs)!=frozen['total_grib_bytes'] or frozen['total_grib_bytes']>p['budgets']['total_grib_bytes']:raise ValueError('Root snapshot byte budget differs')
    return p,jobs


def ranges():
    p,jobs=checked_jobs()
    with ThreadPoolExecutor(max_workers=p['budgets']['workers']) as pool:
        for i,_ in enumerate(pool.map(one_range,jobs),1):
            if i%60==0:print('Snapshot ranges',i,'/',len(jobs),flush=True)


def station():
    import requests
    spec=read(EXPERIMENT)['station_context'];path=DIRECTORY/'station/GHCNh_KSI0000RKSL_2026.psv';receipt_path=path.with_suffix('.psv.receipt.json')
    if path.exists():
        if digest(path)!=read(receipt_path)['sha256']:raise ValueError('Preserved station source changed')
        print('Reused complete2026 station source',flush=True);return
    original=read(receipt_path) if receipt_path.exists() else None
    if original and original['status']!=200:raise ValueError('Review preserved failed station receipt')
    with requests.get(spec['new_url'],headers={'Accept-Encoding':'identity'},stream=True,timeout=30) as response:
        response.raise_for_status();chunks=[];size=0
        for chunk in response.iter_content(65536):
            size+=len(chunk)
            if size>spec['max_bytes']:raise ValueError('Station source exceeds registered cap')
            chunks.append(chunk)
        data=b''.join(chunks)
        if len(data.splitlines()[0].decode('utf-8-sig').split('|'))!=329:raise ValueError('Expected GHCNh329column physical-unit schema')
        if original and sha256(data).hexdigest()!=original['sha256']:raise ValueError('Restored station source differs')
        path.parent.mkdir(exist_ok=True)
        with path.open('xb') as f:f.write(data)
        if original is None:save(receipt_path,dict(url=spec['new_url'],status=response.status_code,bytes=size,sha256=digest(path),retrieved_at=datetime.now(timezone.utc).isoformat(),last_modified=response.headers.get('Last-Modified'),publication_clock_verified=False))
    print('Collected2026 station source',size,'bytes',flush=True)


def decode(check=False):
    import eccodes
    import numpy as np
    p,jobs=checked_jobs();groups={}
    for directory,job in jobs:groups.setdefault(directory,[]).append(job)
    keys=['edition','centre','discipline','parameterCategory','parameterNumber','typeOfFirstFixedSurface','level','units','dataDate','dataTime','indicatorOfUnitOfTimeRange','forecastTime','stepType','validityDate','validityTime','gridType','Ni','Nj','uvRelativeToGrid','iDirectionIncrementInDegrees','jDirectionIncrementInDegrees','iScansNegatively','jScansPositively','jPointsAreConsecutive','alternativeRowScanning','latitudeOfFirstGridPointInDegrees','longitudeOfFirstGridPointInDegrees']
    count=0
    for directory,local in groups.items():
        case=read(directory/'protocol.json');target=directory/'decoded.json';records=[];hashes={}
        existing=target.exists()
        for job in local:
            path=directory/'raw'/job['resolution']/f"f{job['hour']:03d}"/(job['field']+'.grib2');r=read(path.with_suffix('.grib2.receipt.json'));data=path.read_bytes();validate_grib_message(data)
            validate_range(r['status'],r['content_range'],r['content_length'],start=job['offset'],end=job['end'],total=job['object_bytes'])
            if r['sha256']!=digest(path) or r['etag']!=job['etag'] or len(data)!=job['bytes'] or r['admitted'] is not True:raise ValueError('Raw snapshot source changed')
            with path.open('rb') as source:
                gid=eccodes.codes_grib_new_from_file(source)
                try:
                    m={key:(eccodes.codes_get_long(gid,key) if key in ('centre','typeOfFirstFixedSurface') else eccodes.codes_get(gid,key)) for key in keys}
                    m['fixed_surface_decoder_alias']=eccodes.codes_get(gid,'typeOfFirstFixedSurface')
                    near=eccodes.codes_grib_find_nearest(gid,p['point']['latitude'],p['point']['longitude'],is_lsm=False,npoints=1)[0]
                    m.update(latitude=float(near['lat']),longitude=float(near['lon']),distance_km=float(near['distance']),index=int(near['index']),native_value=float(near['value']))
                    if not np.isclose(eccodes.codes_get_double_element(gid,'values',m['index']),m['native_value'],atol=1e-12,rtol=0):raise ValueError('Direct packed value differs from nearest grid result')
                    physical=admitted_value(job['field'],m,origin=case['origin_utc'],hour=18,target=case['target_date_kst'],spacing=case['grids'][job['resolution']]['spacing'],object_modified=job['object_modified'],point=p['point'])
                    records.append(dict(field=job['field'],resolution=job['resolution'],hour=18,origin_utc=case['origin_utc'],object_modified=job['object_modified'],metadata=m,
                        source_file=path.relative_to(directory).as_posix(),latitude=m['latitude'],longitude=m['longitude'],spacing_degrees=case['grids'][job['resolution']]['spacing'],**physical))
                finally:eccodes.codes_release(gid)
                if eccodes.codes_grib_new_from_file(source) is not None:raise ValueError('Unexpected multi-message snapshot')
            hashes[path.relative_to(directory).as_posix()]=digest(path)
        result=dict(protocol_sha256=digest(directory/'protocol.json'),plan_sha256=digest(directory/'plan.json'),records=records,source_hashes=hashes,
            decoder=dict(python=sys.version,eccodes_python=eccodes.__version__,eccodes_api=eccodes.codes_get_api_version(),numpy=np.__version__,dll_sha256=digest(Path(eccodes.__file__).parent/'eccodes.dll')),
            producer_sha256=digest(Path(__file__)))
        if check or existing:
            old_result=read(target)
            if {k:v for k,v in result.items() if k!='producer_sha256'}!={k:v for k,v in old_result.items() if k!='producer_sha256'}:raise ValueError('Full physical snapshot value replay differs')
        else:save(target,result)
        count+=1
        if count%10==0 or count==len(groups):print('Snapshot decode'+(' replay PASS' if check else ''),count,'/',len(groups),flush=True)
    print('Full snapshot value'+(' replay PASS' if check else ' decode PASS'),len(jobs),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['register','metadata','plan','ranges','station','decode','decode-check']);args=parser.parse_args()
    if args.stage=='decode-check':decode(check=True)
    else:globals()[args.stage]()
