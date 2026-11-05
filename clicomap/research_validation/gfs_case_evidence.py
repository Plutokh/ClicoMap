"""Admission replay of a bounded archived-forecast case, without model fitting."""
from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .gfs_binary_headers import headers
from .gfs_forecast_inputs import FIELDS,admitted_value,daily_summary,inventory_ranges,utc,validate_range


def audit(directory):
    directory=Path(directory);read=lambda p:json.loads(Path(p).read_text(encoding='utf-8'));digest=lambda p:sha256(Path(p).read_bytes()).hexdigest()
    protocol=read(directory/'protocol.json');plan=read(directory/'plan.json');decoded=read(directory/'decoded.json');daily=read(directory/'daily_forecast.json')
    if protocol['version']!='gfs_archived_forecast_case_v1' or protocol['no_model_fit'] is not True or protocol['no_model_promotion'] is not True or protocol['selected_after_failure_inspection'] is not True:raise ValueError('Forecast case research scope differs')
    if plan['protocol_sha256']!=digest(directory/'protocol.json') or decoded['protocol_sha256']!=plan['protocol_sha256'] or decoded['plan_sha256']!=digest(directory/'plan.json'):raise ValueError('Forecast case lineage differs')
    if digest(directory/'definitions/collection-producer-v1.py')!=plan['producer_sha256']:raise ValueError('Original collection producer changed')
    if digest(directory/'definitions/decoder-producer-v1.py')!=decoded['producer_sha256']:raise ValueError('Original decoder producer changed')
    for name,expected in plan['sources'].items():
        path=directory/name
        if digest(path)!=expected:raise ValueError('GFS source metadata changed')
        receipt=read(path.with_suffix(path.suffix+'.receipt.json'))
        if receipt['status']!=200 or receipt['sha256']!=expected:raise ValueError('GFS metadata response differs')
    ns={'s':'http://s3.amazonaws.com/doc/2006-03-01/'};rebuilt_jobs=[]
    for resolution,grid in protocol['grids'].items():
        for hour in grid['hours']:
            key=f"gfs.{utc(protocol['origin_utc']):%Y%m%d}/{utc(protocol['origin_utc']):%H}/atmos/gfs.t{utc(protocol['origin_utc']):%H}z.pgrb2.{resolution}.f{hour:03d}"
            stem=f'{resolution}-f{hour:03d}';root=ET.fromstring((directory/'metadata'/(stem+'.xml')).read_bytes())
            objects=[item for item in root.findall('s:Contents',ns) if item.findtext('s:Key',namespaces=ns)==key]
            if len(objects)!=1:raise ValueError('Exact forecast object is absent')
            obj=objects[0];modified=obj.findtext('s:LastModified',namespaces=ns);total=int(obj.findtext('s:Size',namespaces=ns));etag=obj.findtext('s:ETag',namespaces=ns)
            if not utc(protocol['origin_utc'])<=utc(modified)<=utc(protocol['prediction_cutoff_utc']):raise ValueError('Forecast source is later than cutoff')
            selected=inventory_ranges((directory/'metadata'/(stem+'.idx')).read_text(encoding='utf-8'),origin=protocol['origin_utc'],hour=hour,total_bytes=total,max_message_bytes=protocol['budgets']['message_bytes'])
            for field,row in selected.items():rebuilt_jobs.append(dict(resolution=resolution,hour=hour,key=key,field=field,object_modified=modified,object_bytes=total,etag=etag,**row))
    if rebuilt_jobs!=plan['jobs'] or sum(j['bytes'] for j in rebuilt_jobs)!=plan['total_grib_bytes'] or plan['total_grib_bytes']>protocol['budgets']['total_grib_bytes']:raise ValueError('Forecast byte plan replay differs')
    records={(r['resolution'],r['hour'],r['field']):r for r in decoded['records']}
    if len(records)!=len(decoded['records']) or len(records)!=len(rebuilt_jobs):raise ValueError('Forecast field cases differ')
    sources={};fallbacks=0
    for job in rebuilt_jobs:
        relative=f"raw/{job['resolution']}/f{job['hour']:03d}/{job['field']}.grib2";path=directory/relative;receipt=read(path.with_suffix('.grib2.receipt.json'));data=path.read_bytes();sources[relative]=digest(path)
        if receipt['sha256']!=sources[relative] or len(data)!=job['bytes'] or receipt['etag']!=job['etag'] or receipt['admitted'] is not True or receipt['downloaded_bytes']!=len(data):raise ValueError('Forecast byte receipt differs')
        if receipt['url']!='https://noaa-gfs-bdp-pds.s3.amazonaws.com/'+job['key'] or receipt['request']['Range']!=f"bytes={job['offset']}-{job['end']}" or receipt['request']['If-Match']!=job['etag']:raise ValueError('Forecast request differs')
        validate_range(receipt['status'],receipt['content_range'],receipt['content_length'],start=job['offset'],end=job['end'],total=job['object_bytes'])
        record=records[(job['resolution'],job['hour'],job['field'])];m=record['metadata'];binary=headers(data)
        if any(binary[key]!=m[key] for key in binary):raise ValueError('Independent binary forecast clock/variable/grid headers differ')
        value=admitted_value(job['field'],m,origin=protocol['origin_utc'],hour=job['hour'],target=protocol['target_date_kst'],spacing=protocol['grids'][job['resolution']]['spacing'],object_modified=job['object_modified'],point=protocol['point'])
        if any(record[key]!=expected for key,expected in value.items()) or record['latitude']!=m['latitude'] or record['longitude']!=m['longitude'] or record['origin_utc']!=protocol['origin_utc'] or record['source_file']!=relative or record['object_modified']!=job['object_modified'] or record['spacing_degrees']!=protocol['grids'][job['resolution']]['spacing']:
            raise ValueError('Forecast physical conversion replay differs')
        fallbacks+=m['units']=='unknown'
    if sources!=decoded['source_hashes']:raise ValueError('Decoded forecast source hashes differ')
    actual=daily_summary([r for r in decoded['records'] if r['resolution']=='1p00'],target=protocol['target_date_kst'],origin=protocol['origin_utc'],hours=protocol['grids']['1p00']['hours'])
    if actual!=daily:raise ValueError('Daily forecast approximation replay differs')
    comparison={}
    for field in FIELDS:
        coarse=records[('1p00',18,field)];fine=records[('0p25',18,field)]
        comparison[field]=dict(coarse=coarse['value'],fine=fine['value'],fine_minus_coarse=fine['value']-coarse['value'],valid_kst=fine['valid_kst'])
    return dict(version=protocol['version'],samples=len(records),grib_bytes=sum(len((directory/name).read_bytes()) for name in sources),
        independent_binary_headers_replayed=True,native_unit_fallback_samples=int(fallbacks),point=protocol['point'],daily_forecast=daily,
        grid_sensitivity=comparison,grid_distances_km={resolution:records[(resolution,18,'temperature_c')]['metadata']['distance_km'] for resolution in protocol['grids']},
        archive_objects_modified_before_cutoff=True,operational_availability_certified=False,pm_prediction_skill_evaluated=False,policy_causality_validated=False,no_model_promotion=True)


def load(directory):
    directory=Path(directory);receipt=json.loads((directory/'collection.json').read_text(encoding='utf-8'))
    actual={p.relative_to(directory).as_posix() for p in directory.rglob('*') if p.is_file() and p.name!='collection.json'}
    if set(receipt['files'])!=actual:raise ValueError('Incomplete forecast case file manifest')
    for name,expected in receipt['files'].items():
        if sha256((directory/name).read_bytes()).hexdigest()!=expected:raise ValueError('Forecast case evidence changed: '+name)
    result=audit(directory)
    if result!=receipt['audit']:raise ValueError('Forecast case audit summary differs')
    return dict(audit=result,protocol=json.loads((directory/'protocol.json').read_text(encoding='utf-8')),decoder=json.loads((directory/'decoded.json').read_text(encoding='utf-8'))['decoder'])
