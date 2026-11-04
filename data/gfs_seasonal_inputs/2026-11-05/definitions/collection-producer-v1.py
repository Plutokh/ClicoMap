"""Calendar-registered forecast inputs, reusing the frozen case collector/decoder.

The legacy module's output root is scoped only in this standalone process.
Collection and decoding never change an earlier source bundle or application model.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import csv
from datetime import date,datetime,timedelta,timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.gfs_forecast_inputs import FIELDS,validate_grib_message,validate_range
from scripts.research import collect_gfs_forecast_case as legacy

BUNDLE=ROOT/'data/gfs_seasonal_inputs/2026-11-05'
REFERENCE=ROOT/'data/gfs_forecast_case/2026-11-04'
BASE='https://noaa-gfs-bdp-pds.s3.amazonaws.com/'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save_new(path,value):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    with Path(path).open('x',encoding='utf-8',newline='\n') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.write('\n')


@contextmanager
def scoped_case(directory):
    previous=legacy.BUNDLE;legacy.BUNDLE=Path(directory)
    try:yield
    finally:legacy.BUNDLE=previous


def register():
    dates=[date(2025,m,15).isoformat() for m in range(1,13)]
    reference=read(REFERENCE/'protocol.json')
    protocol=dict(version='gfs_seasonal_inputs_v1',registered_at=datetime.now(timezone.utc).isoformat(),dates=dates,
        selection='2025 monthly15th, fixed calendar rule before this collection; no PM/meteorological labels used to choose dates',
        retrospective=True,new_blind_holdout=False,outer_pm_period_previously_inspected=True,
        point=reference['point'],grids=reference['grids'],fields=FIELDS,
        budgets=dict(total_grib_bytes=192*1024**2,case_grib_bytes=16*1024**2,message_bytes=4*1024**2,metadata_response_bytes=2*1024**2,workers=4),
        clock='06UTC on the previous calendar day; target00KST cutoff; require object origin<=LastModified<=cutoff and physical GRIB initialization/lead/valid clocks',
        spatial='1degree nearest-cell9sample daily proxy;0.25degree09KST single sample, not a fine-grid daily mean',
        observations='Reuse frozen GHCNh Seoul2025 exact UTC SYNOP reports, qualified source223/QC1/FM12. No filling missing samples; daily comparison only when all9 endpoints valid.',
        comparison='Temperature and reported wind speed at the same valid times. Grid-versus-station discrepancy includes unresolved representativeness, height and averaging differences.',
        no_model_fit=True,no_model_promotion=True,pm_skill_evaluated=False,policy_causality_validated=False,
        limits=['Twelve dates are an input feasibility/diagnostic sample, not seasonal PM skill certification',
            'Archive object timing is not certification of delivery to the user in real time',
            'PM and gas publication times and Timestral pretraining overlap remain unverified',
            'Missing dates/fields are reported; no outcome-dependent replacement dates',
            'Observed boundary-layer height and rainfall are not provided by the reused two-variable reference'],
        reused_collector_sha256=digest(Path(legacy.__file__)),clock_contract_sha256=digest(ROOT/'clicomap/research_validation/gfs_forecast_inputs.py'),
        reference_collection_sha256=digest(REFERENCE/'collection.json'),references=reference['references'])
    save_new(BUNDLE/'protocol.json',protocol)
    for stamp in dates:
        target=date.fromisoformat(stamp);origin=datetime.combine(target-timedelta(days=1),datetime.min.time(),tzinfo=timezone.utc)+timedelta(hours=6)
        cutoff=datetime.combine(target,datetime.min.time(),tzinfo=timezone(timedelta(hours=9))).astimezone(timezone.utc)
        case=dict(version='gfs_seasonal_case_v1',target_date_kst=stamp,origin_utc=origin.isoformat(),prediction_cutoff_utc=cutoff.isoformat(),
            point=protocol['point'],grids=protocol['grids'],fields=FIELDS,budgets=dict(total_grib_bytes=protocol['budgets']['case_grib_bytes'],message_bytes=protocol['budgets']['message_bytes'],metadata_response_bytes=protocol['budgets']['metadata_response_bytes']),
            no_model_fit=True,no_model_promotion=True,selection='Registered monthly15th calendar rule; not selected by observed PM')
        save_new(BUNDLE/'cases'/stamp/'protocol.json',case)
    print('Registered12 monthly dates before source metadata/forecast downloads',flush=True)


def checked_protocol():
    p=read(BUNDLE/'protocol.json')
    if digest(Path(legacy.__file__))!=p['reused_collector_sha256'] or digest(ROOT/'clicomap/research_validation/gfs_forecast_inputs.py')!=p['clock_contract_sha256']:
        raise ValueError('Reused collection or clock code changed')
    return p


def metadata():
    p=checked_protocol();jobs=[]
    for stamp in p['dates']:
        directory=BUNDLE/'cases'/stamp;case=read(directory/'protocol.json')
        for resolution,hour,key in legacy.objects(case):
            stem=f'{resolution}-f{hour:03d}'
            jobs.extend([(BASE+'?list-type=2&prefix='+key+'&max-keys=5',directory/'metadata'/(stem+'.xml')),(BASE+key+'.idx',directory/'metadata'/(stem+'.idx'))])
    # fetch_metadata reads only the response budget from this root. Every target
    # path is explicit and independent, so concurrent calls do not switch roots.
    with scoped_case(BUNDLE),ThreadPoolExecutor(max_workers=p['budgets']['workers']) as pool:
        for i,_ in enumerate(pool.map(lambda args:legacy.fetch_metadata(*args),jobs),1):
            if i%20==0:print('Metadata',i,'/',len(jobs),flush=True)


def plan():
    p=checked_protocol();cases=[]
    if (BUNDLE/'plan.json').exists():raise FileExistsError('Preserve registered root plan')
    for stamp in p['dates']:
        directory=BUNDLE/'cases'/stamp
        (directory/'definitions').mkdir(exist_ok=True)
        with scoped_case(directory):
            if not (directory/'plan.json').exists():legacy.plan()
            item=legacy.checked_plan()
        cases.append(dict(date=stamp,plan_sha256=digest(directory/'plan.json'),grib_bytes=item['total_grib_bytes'],jobs=len(item['jobs'])))
    total=sum(c['grib_bytes'] for c in cases)
    if total>p['budgets']['total_grib_bytes']:raise ValueError('All ranges exceed registered total budget; do not download')
    save_new(BUNDLE/'plan.json',dict(protocol_sha256=digest(BUNDLE/'protocol.json'),cases=cases,total_grib_bytes=total,
        producer_sha256=digest(Path(__file__))))
    print('Planned',sum(c['jobs'] for c in cases),'exact GRIB messages,',total,'bytes',flush=True)


def checked_jobs():
    p=checked_protocol();plan=read(BUNDLE/'plan.json')
    if plan['protocol_sha256']!=digest(BUNDLE/'protocol.json'):raise ValueError('Root protocol changed')
    jobs=[]
    for c in plan['cases']:
        directory=BUNDLE/'cases'/c['date']
        if digest(directory/'plan.json')!=c['plan_sha256']:raise ValueError('Registered case plan changed')
        with scoped_case(directory):item=legacy.checked_plan()
        if len(item['jobs'])!=c['jobs'] or item['total_grib_bytes']!=c['grib_bytes']:raise ValueError('Case byte counts changed')
        jobs.extend((directory,job) for job in item['jobs'])
    if sum(j['bytes'] for _,j in jobs)!=plan['total_grib_bytes'] or plan['total_grib_bytes']>p['budgets']['total_grib_bytes']:raise ValueError('Root byte counts changed')
    return p,jobs


def one_range(args):
    import requests
    directory,job=args
    path=directory/'raw'/job['resolution']/f"f{job['hour']:03d}"/(job['field']+'.grib2');receipt_path=path.with_suffix('.grib2.receipt.json')
    if path.exists():
        r=read(receipt_path)
        if r['sha256']!=digest(path) or r['admitted'] is not True:raise ValueError('Preserved raw range differs')
        validate_grib_message(path.read_bytes());return
    original=read(receipt_path) if receipt_path.exists() else None
    if original and original.get('admitted') is not True:raise ValueError('A failed range receipt needs review; never overwrite it')
    path.parent.mkdir(parents=True,exist_ok=True)
    headers={'Range':f"bytes={job['offset']}-{job['end']}",'If-Match':job['etag'],'Accept-Encoding':'identity'}
    with requests.get(BASE+job['key'],headers=headers,stream=True,timeout=30) as response:
        r=dict(url=BASE+job['key'],request=headers,status=response.status_code,content_range=response.headers.get('Content-Range'),
            content_length=response.headers.get('Content-Length'),etag=response.headers.get('ETag'),retrieved_at=datetime.now(timezone.utc).isoformat())
        try:
            validate_range(response.status_code,r['content_range'],r['content_length'],start=job['offset'],end=job['end'],total=job['object_bytes'])
            if r['etag']!=job['etag']:raise ValueError('Forecast ETag changed')
        except (TypeError,ValueError):
            if original is None:save_new(receipt_path,dict(r,downloaded_bytes=0,admitted=False))
            raise
        chunks=[];count=0
        for chunk in response.iter_content(65536):
            count+=len(chunk)
            if count>job['bytes']:raise ValueError('Range body exceeds the registered length')
            chunks.append(chunk)
        data=b''.join(chunks)
        if len(data)!=job['bytes']:raise ValueError('Incomplete GRIB range')
        validate_grib_message(data)
        if original and sha256(data).hexdigest()!=original['sha256']:raise ValueError('Restored payload differs from the preserved collection')
        with path.open('xb') as output:output.write(data)
        if original is None:save_new(receipt_path,dict(r,downloaded_bytes=count,admitted=True,sha256=digest(path)))


def ranges():
    p,jobs=checked_jobs()
    with ThreadPoolExecutor(max_workers=p['budgets']['workers']) as pool:
        for i,_ in enumerate(pool.map(one_range,jobs),1):
            if i%30==0:print('GRIB ranges',i,'/',len(jobs),flush=True)


def decode(check=False):
    p,_=checked_jobs();rows=[]
    for stamp in p['dates']:
        directory=BUNDLE/'cases'/stamp
        with scoped_case(directory):
            if not check and (directory/'decoded.json').exists():
                legacy.decode(check=True)
            else:legacy.decode(check=check)
        day=read(directory/'daily_forecast.json')
        for field,stat in day['fields'].items():rows.append(dict(date=stamp,field=field,**stat,**day['grid'],origin_utc=day['origin_utc']))
        print('Decoded',stamp,flush=True)
    target=BUNDLE/'daily_forecasts.csv'
    if not check:
        with target.open('x',encoding='utf-8',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator='\n');writer.writeheader();writer.writerows(rows)
    else:
        with target.open(encoding='utf-8',newline='') as stream:old=list(csv.DictReader(stream))
        if [{k:str(v) for k,v in row.items()} for row in rows]!=old:raise ValueError('Daily forecasts differ')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['register','metadata','plan','ranges','decode','decode-check']);args=parser.parse_args()
    if args.stage=='decode-check':decode(check=True)
    else:globals()[args.stage]()
