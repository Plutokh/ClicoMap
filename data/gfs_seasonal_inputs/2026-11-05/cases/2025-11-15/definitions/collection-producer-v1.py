"""Bounded archived-forecast intake; decode uses an isolated ecCodes environment.

This one known failure-day case is input feasibility research, not model skill.
"""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.gfs_forecast_inputs import FIELDS,utc,target_window,inventory_ranges,validate_range,validate_grib_message,admitted_value,daily_summary

BUNDLE=ROOT/'data/gfs_forecast_case/2026-11-04'
DISCOVERY=ROOT/'tmp/planning/gfs72/sources'
BASE='https://noaa-gfs-bdp-pds.s3.amazonaws.com/'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):Path(path).write_bytes((json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode())
def verify(path,expected):
    if digest(path)!=expected:raise ValueError('Source changed: '+str(path))


def register():
    BUNDLE.mkdir(parents=True,exist_ok=True)
    if (BUNDLE/'protocol.json').exists():raise FileExistsError('Preserve registered case')
    save(BUNDLE/'protocol.json',dict(version='gfs_archived_forecast_case_v1',registered_at=datetime.now(timezone.utc).isoformat(),
        target_date_kst='2026-05-02',origin_utc='2026-05-01T06:00:00+00:00',prediction_cutoff_utc='2026-05-01T15:00:00+00:00',
        point=dict(latitude=37.5667,longitude=126.9667,basis='Same Seoul SSOD reference location; not25 district observations'),
        grids={'1p00':dict(spacing=1.,hours=list(range(9,34,3)),role='Coarse nearest-cell forecast proxy;3-hour KST daily approximation'),
               '0p25':dict(spacing=.25,hours=[18],role='Native finer grid comparison at09KST only; no daily mean from one sample')},
        fields=FIELDS,budgets=dict(total_grib_bytes=16*1024**2,message_bytes=4*1024**2,metadata_response_bytes=2*1024**2),
        transfer='Exact inventory byte ranges, HTTP206/Content-Range/ETag/GRIB2 length checks; reject full-file responses before reading body',
        admission='Archive object LastModified<=prediction cutoff, original GRIB init/valid/lead/unit/level/grid checks; live delivery availability not certified',
        spatial='Nearest grid cell without land mask or bilinear interpolation; retain coordinates/distance and resolution proxy status',
        daily='Nine3-hour forecasts from00KST to next00KST, trapezoidal mean; wind speed computed per-time vector norm before integration',
        selected_after_failure_inspection=True,scope='One known failure-day input feasibility, not independent validation or evidence of May2 PM cause',
        no_model_fit=True,no_model_promotion=True,policy_causality_validated=False,
        references=['https://registry.opendata.aws/noaa-gfs-bdp-pds/','https://www.nco.ncep.noaa.gov/pmb/products/gfs/',
            'https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-2-0-3.shtml','https://pypi.org/project/eccodes/']))
    print('Registered bounded May2 forecast-input case before GRIB download',flush=True)


def fetch_metadata(url,path):
    import requests
    receipt_path=path.with_suffix(path.suffix+'.receipt.json');path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        receipt=read(receipt_path);verify(path,receipt['sha256'])
        if receipt['url']!=url or receipt['status']!=200:raise ValueError('Existing metadata response differs')
        return
    cap=read(BUNDLE/'protocol.json')['budgets']['metadata_response_bytes']
    with requests.get(url,headers={'Accept-Encoding':'identity'},stream=True,timeout=30) as response:
        chunks=[];size=0
        for chunk in response.iter_content(65536):
            size+=len(chunk)
            if size>cap:raise ValueError('Metadata exceeds registered cap')
            chunks.append(chunk)
        path.write_bytes(b''.join(chunks));save(receipt_path,dict(url=url,status=response.status_code,bytes=size,sha256=digest(path),retrieved_at=datetime.now(timezone.utc).isoformat()))
        response.raise_for_status()


def objects(protocol):
    origin=utc(protocol['origin_utc'])
    for resolution,grid in protocol['grids'].items():
        for hour in grid['hours']:
            key=f'gfs.{origin:%Y%m%d}/{origin:%H}/atmos/gfs.t{origin:%H}z.pgrb2.{resolution}.f{hour:03d}'
            yield resolution,hour,key


def metadata():
    protocol=read(BUNDLE/'protocol.json');definitions=BUNDLE/'definitions';definitions.mkdir(exist_ok=True)
    for name in ('registry.html','inventory.html'):
        target=definitions/name
        if not target.exists():shutil.copyfile(DISCOVERY/name,target);shutil.copyfile(DISCOVERY/(name+'.receipt.json'),definitions/(name+'.receipt.json'))
    for category in (0,2,3):
        fetch_metadata(f'https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-2-0-{category}.shtml',definitions/f'parameter-category{category}.html')
    for resolution,hour,key in objects(protocol):
        stem=f'{resolution}-f{hour:03d}'
        fetch_metadata(BASE+'?list-type=2&prefix='+key+'&max-keys=5',BUNDLE/'metadata'/(stem+'.xml'))
        fetch_metadata(BASE+key+'.idx',BUNDLE/'metadata'/(stem+'.idx'))
        print('Metadata',stem,flush=True)


def planned():
    protocol=read(BUNDLE/'protocol.json');jobs=[];sources={};ns={'s':'http://s3.amazonaws.com/doc/2006-03-01/'}
    for resolution,hour,key in objects(protocol):
        stem=f'{resolution}-f{hour:03d}';xml=BUNDLE/'metadata'/(stem+'.xml');index=BUNDLE/'metadata'/(stem+'.idx')
        for path in (xml,index):
            receipt=read(path.with_suffix(path.suffix+'.receipt.json'));verify(path,receipt['sha256'])
            if receipt['status']!=200:raise ValueError('Unverified GFS metadata')
            sources[path.relative_to(BUNDLE).as_posix()]=digest(path)
        matches=[item for item in ET.fromstring(xml.read_bytes()).findall('s:Contents',ns) if item.findtext('s:Key',namespaces=ns)==key]
        if len(matches)!=1:raise ValueError('Exact archived forecast object absent')
        item=matches[0];modified=item.findtext('s:LastModified',namespaces=ns);size=int(item.findtext('s:Size',namespaces=ns));etag=item.findtext('s:ETag',namespaces=ns)
        if not utc(protocol['origin_utc'])<=utc(modified)<=utc(protocol['prediction_cutoff_utc']):raise ValueError('Forecast object updated after cutoff')
        selected=inventory_ranges(index.read_text(encoding='utf-8'),origin=protocol['origin_utc'],hour=hour,total_bytes=size,max_message_bytes=protocol['budgets']['message_bytes'])
        for field,row in selected.items():jobs.append(dict(resolution=resolution,hour=hour,key=key,field=field,object_modified=modified,object_bytes=size,etag=etag,**row))
    total=sum(job['bytes'] for job in jobs)
    if total>protocol['budgets']['total_grib_bytes']:raise ValueError('Planned ranges exceed total GRIB budget')
    return dict(protocol_sha256=digest(BUNDLE/'protocol.json'),sources=sources,jobs=jobs,total_grib_bytes=total,full_object_bytes=sum({j['key']:j['object_bytes'] for j in jobs}.values()),producer_sha256=digest(Path(__file__)))


def plan():
    if (BUNDLE/'plan.json').exists():raise FileExistsError('Preserve collected source plan')
    original=BUNDLE/'definitions/collection-producer-v1.py'
    if original.exists():verify(original,digest(Path(__file__)))
    else:original.write_bytes(Path(__file__).read_bytes())
    result=planned();save(BUNDLE/'plan.json',result)
    print('Planned',len(result['jobs']),'messages;',result['total_grib_bytes'],'bytes instead of',result['full_object_bytes'],'full bytes',flush=True)


def checked_plan():
    frozen=read(BUNDLE/'plan.json');rebuilt=planned()
    if {k:v for k,v in frozen.items() if k!='producer_sha256'}!={k:v for k,v in rebuilt.items() if k!='producer_sha256'}:raise ValueError('Registered byte plan changed')
    # Keep the pre-download producer exactly, even if a later decoding repair
    # changes this script. Never rewrite the collected plan or raw GRIB data.
    original=BUNDLE/'definitions/collection-producer-v1.py'
    verify(original,frozen['producer_sha256'])
    return frozen


def ranges():
    import requests
    plan=checked_plan()
    for job in plan['jobs']:
        path=BUNDLE/'raw'/job['resolution']/f"f{job['hour']:03d}"/(job['field']+'.grib2');path.parent.mkdir(parents=True,exist_ok=True);receipt_path=path.with_suffix('.grib2.receipt.json')
        if path.exists():
            receipt=read(receipt_path);verify(path,receipt['sha256']);validate_grib_message(path.read_bytes());continue
        if receipt_path.exists():raise ValueError('Review preserved failed range response')
        headers={'Range':f"bytes={job['offset']}-{job['end']}",'If-Match':job['etag'],'Accept-Encoding':'identity'}
        with requests.get(BASE+job['key'],headers=headers,stream=True,timeout=30) as response:
            receipt=dict(url=BASE+job['key'],request=headers,status=response.status_code,content_range=response.headers.get('Content-Range'),content_length=response.headers.get('Content-Length'),etag=response.headers.get('ETag'),retrieved_at=datetime.now(timezone.utc).isoformat())
            try:
                validate_range(response.status_code,receipt['content_range'],receipt['content_length'],start=job['offset'],end=job['end'],total=job['object_bytes'])
                if receipt['etag']!=job['etag']:raise ValueError('Forecast object ETag changed')
            except (TypeError,ValueError):
                receipt['downloaded_bytes']=0;receipt['admitted']=False;save(receipt_path,receipt);raise
            chunks=[];count=0
            for chunk in response.iter_content(65536):
                count+=len(chunk)
                if count>job['bytes']:raise ValueError('Range response exceeded planned length')
                chunks.append(chunk)
            data=b''.join(chunks)
            if len(data)!=job['bytes']:raise ValueError('Incomplete GRIB range')
            validate_grib_message(data);path.write_bytes(data);receipt.update(downloaded_bytes=len(data),sha256=digest(path),admitted=True);save(receipt_path,receipt)
        print('Collected',job['resolution'],job['hour'],job['field'],len(data),flush=True)


def decode(*,check=False):
    import eccodes
    import numpy as np
    protocol=read(BUNDLE/'protocol.json');plan=checked_plan()
    if not check and (BUNDLE/'decoded.json').exists():raise FileExistsError('Preserve first decoded forecast case')
    keys=['edition','centre','discipline','parameterCategory','parameterNumber','typeOfFirstFixedSurface','level','units','dataDate','dataTime',
        'indicatorOfUnitOfTimeRange','forecastTime','stepType','validityDate','validityTime','gridType','Ni','Nj','uvRelativeToGrid',
        'iDirectionIncrementInDegrees','jDirectionIncrementInDegrees','iScansNegatively','jScansPositively','jPointsAreConsecutive','alternativeRowScanning',
        'latitudeOfFirstGridPointInDegrees','longitudeOfFirstGridPointInDegrees']
    records=[];sources={}
    for job in plan['jobs']:
        path=BUNDLE/'raw'/job['resolution']/f"f{job['hour']:03d}"/(job['field']+'.grib2');receipt=read(path.with_suffix('.grib2.receipt.json'));verify(path,receipt['sha256']);data=path.read_bytes();validate_grib_message(data)
        validate_range(receipt['status'],receipt['content_range'],receipt['content_length'],start=job['offset'],end=job['end'],total=job['object_bytes'])
        if receipt['etag']!=job['etag'] or receipt['downloaded_bytes']!=job['bytes'] or len(data)!=job['bytes']:raise ValueError('Raw range lineage differs')
        with path.open('rb') as source:
            gid=eccodes.codes_grib_new_from_file(source)
            try:
                # Code tables can return aliases (kwbc/sfc); use numeric GRIB
                # identifiers for physical admission and retain the raw alias.
                numeric={'centre','typeOfFirstFixedSurface'}
                m={key:(eccodes.codes_get_long(gid,key) if key in numeric else eccodes.codes_get(gid,key)) for key in keys}
                m['fixed_surface_decoder_alias']=eccodes.codes_get(gid,'typeOfFirstFixedSurface')
                near=eccodes.codes_grib_find_nearest(gid,protocol['point']['latitude'],protocol['point']['longitude'],is_lsm=False,npoints=1)[0]
                m.update(latitude=float(near['lat']),longitude=float(near['lon']),distance_km=float(near['distance']),index=int(near['index']),native_value=float(near['value']))
                direct=eccodes.codes_get_double_element(gid,'values',m['index'])
                if not np.isclose(direct,m['native_value'],rtol=0,atol=1e-12):raise ValueError('Direct grid element differs from nearest-cell result')
                converted=admitted_value(job['field'],m,origin=protocol['origin_utc'],hour=job['hour'],target=protocol['target_date_kst'],spacing=protocol['grids'][job['resolution']]['spacing'],object_modified=job['object_modified'],point=protocol['point'])
                records.append(dict(field=job['field'],resolution=job['resolution'],spacing_degrees=protocol['grids'][job['resolution']]['spacing'],hour=job['hour'],origin_utc=protocol['origin_utc'],object_modified=job['object_modified'],source_file=path.relative_to(BUNDLE).as_posix(),metadata=m,latitude=m['latitude'],longitude=m['longitude'],**converted))
            finally:eccodes.codes_release(gid)
            if eccodes.codes_grib_new_from_file(source) is not None:raise ValueError('More than one physical GRIB message')
        sources[path.relative_to(BUNDLE).as_posix()]=digest(path)
    environment=dict(eccodes_python=eccodes.__version__,eccodes_api=eccodes.codes_get_api_version(),numpy=np.__version__,python=sys.version,
        dll_sha256=digest(Path(eccodes.__file__).parent/'eccodes.dll'))
    result=dict(protocol_sha256=digest(BUNDLE/'protocol.json'),plan_sha256=digest(BUNDLE/'plan.json'),source_hashes=sources,records=records,decoder=environment,producer_sha256=digest(Path(__file__)),contract_sha256=digest(ROOT/'clicomap/research_validation/gfs_forecast_inputs.py'))
    daily=daily_summary([r for r in records if r['resolution']=='1p00'],target=protocol['target_date_kst'],origin=protocol['origin_utc'],hours=protocol['grids']['1p00']['hours'])
    if check:
        recorded=read(BUNDLE/'decoded.json');verify(BUNDLE/'definitions/decoder-producer-v1.py',recorded['producer_sha256'])
        # Preserve the original writing code, but permit a later CLI repair
        # only when every actual metadata/value/environment result is equal.
        if {k:v for k,v in result.items() if k!='producer_sha256'}!={k:v for k,v in recorded.items() if k!='producer_sha256'} or daily!=read(BUNDLE/'daily_forecast.json'):raise ValueError('Full raw GRIB numerical replay differs')
        print('Full raw GRIB clock/unit/grid/value and daily integration replay PASS',len(records),flush=True)
    else:
        original=BUNDLE/'definitions/decoder-producer-v1.py'
        if original.exists():verify(original,digest(Path(__file__)))
        else:original.write_bytes(Path(__file__).read_bytes())
        save(BUNDLE/'decoded.json',result);save(BUNDLE/'daily_forecast.json',daily);print('Decoded',len(records),'forecast field samples; no model fit or promotion',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=['register','metadata','plan','ranges','decode','verify']);args=parser.parse_args()
    if args.stage=='verify':decode(check=True)
    else:{'register':register,'metadata':metadata,'plan':plan,'ranges':ranges,'decode':decode}[args.stage]()
