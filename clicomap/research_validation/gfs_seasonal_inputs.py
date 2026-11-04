"""Replay seasonal forecast physical inputs; this does not certify PM skill."""
from datetime import date,datetime,timedelta,timezone
from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .gfs_binary_headers import headers
from .gfs_forecast_inputs import FIELDS,admitted_value,daily_summary,inventory_ranges,target_window,utc,validate_range

BASE='https://noaa-gfs-bdp-pds.s3.amazonaws.com/'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def audit_case(directory,root):
    directory=Path(directory);p=read(directory/'protocol.json');plan=read(directory/'plan.json');decoded=read(directory/'decoded.json')
    day=date.fromisoformat(p['target_date_kst']);origin=datetime.combine(day-timedelta(days=1),datetime.min.time(),tzinfo=timezone.utc)+timedelta(hours=6)
    cutoff=origin+timedelta(hours=9)
    if (p['version']!='gfs_seasonal_case_v1' or p['target_date_kst'] not in root['dates'] or p['fields']!=FIELDS or
        p['origin_utc']!=origin.isoformat() or p['prediction_cutoff_utc']!=cutoff.isoformat() or p['point']!=root['point'] or p['grids']!=root['grids'] or
        p['no_model_fit'] is not True or p['no_model_promotion'] is not True):raise ValueError('Seasonal case protocol differs')
    if plan['protocol_sha256']!=digest(directory/'protocol.json') or decoded['protocol_sha256']!=plan['protocol_sha256'] or decoded['plan_sha256']!=digest(directory/'plan.json'):
        raise ValueError('Seasonal source lineage differs')
    if digest(directory/'definitions/collection-producer-v1.py')!=root['reused_collector_sha256'] or plan['producer_sha256']!=root['reused_collector_sha256']:
        raise ValueError('Original case collection producer differs')
    if digest(directory/'definitions/decoder-producer-v1.py')!=decoded['producer_sha256'] or decoded['producer_sha256']!=root['reused_collector_sha256']:
        raise ValueError('Original physical decoder producer differs')
    jobs=[];ns={'s':'http://s3.amazonaws.com/doc/2006-03-01/'};sources={}
    for resolution,grid in p['grids'].items():
        for hour in grid['hours']:
            key=f'gfs.{origin:%Y%m%d}/{origin:%H}/atmos/gfs.t{origin:%H}z.pgrb2.{resolution}.f{hour:03d}';stem=f'{resolution}-f{hour:03d}'
            listing=directory/'metadata'/(stem+'.xml');index=directory/'metadata'/(stem+'.idx')
            for path,url in [(listing,BASE+'?list-type=2&prefix='+key+'&max-keys=5'),(index,BASE+key+'.idx')]:
                receipt=read(path.with_suffix(path.suffix+'.receipt.json'));h=digest(path);sources[path.relative_to(directory).as_posix()]=h
                if receipt['status']!=200 or receipt['url']!=url or receipt['sha256']!=h or receipt['bytes']!=path.stat().st_size:raise ValueError('Forecast metadata receipt differs')
            objects=[o for o in ET.fromstring(listing.read_bytes()).findall('s:Contents',ns) if o.findtext('s:Key',namespaces=ns)==key]
            if len(objects)!=1:raise ValueError('Exact archived object is absent')
            obj=objects[0];modified=obj.findtext('s:LastModified',namespaces=ns);total=int(obj.findtext('s:Size',namespaces=ns));etag=obj.findtext('s:ETag',namespaces=ns)
            if not origin<=utc(modified)<=cutoff:raise ValueError('Archived object is later than the prediction cutoff')
            selected=inventory_ranges(index.read_text(encoding='utf-8'),origin=p['origin_utc'],hour=hour,total_bytes=total,max_message_bytes=p['budgets']['message_bytes'])
            for field,row in selected.items():jobs.append(dict(resolution=resolution,hour=hour,key=key,field=field,object_modified=modified,object_bytes=total,etag=etag,**row))
    if jobs!=plan['jobs'] or sources!=plan['sources'] or sum(j['bytes'] for j in jobs)!=plan['total_grib_bytes'] or plan['total_grib_bytes']>root['budgets']['case_grib_bytes']:
        raise ValueError('Seasonal forecast byte plan differs')
    records={(r['resolution'],r['hour'],r['field']):r for r in decoded['records']}
    if len(records)!=len(jobs) or len(records)!=len(decoded['records']):raise ValueError('Duplicate or missing physical forecast fields')
    raw_hashes={};distances={}
    for job in jobs:
        relative=f"raw/{job['resolution']}/f{job['hour']:03d}/{job['field']}.grib2";path=directory/relative;receipt=read(path.with_suffix('.grib2.receipt.json'));raw=path.read_bytes();raw_hashes[relative]=digest(path)
        if receipt['admitted'] is not True or receipt['sha256']!=raw_hashes[relative] or len(raw)!=job['bytes'] or receipt['downloaded_bytes']!=len(raw) or receipt['etag']!=job['etag']:
            raise ValueError('Seasonal raw payload or receipt differs')
        if receipt['url']!=BASE+job['key'] or receipt['request']!={'Range':f"bytes={job['offset']}-{job['end']}",'If-Match':job['etag'],'Accept-Encoding':'identity'}:
            raise ValueError('Seasonal exact-range request differs')
        validate_range(receipt['status'],receipt['content_range'],receipt['content_length'],start=job['offset'],end=job['end'],total=job['object_bytes'])
        record=records[(job['resolution'],job['hour'],job['field'])];m=record['metadata'];physical=headers(raw)
        if any(m[k]!=v for k,v in physical.items()):raise ValueError('Independent binary variable/grid/time headers differ')
        value=admitted_value(job['field'],m,origin=p['origin_utc'],hour=job['hour'],target=p['target_date_kst'],spacing=p['grids'][job['resolution']]['spacing'],object_modified=job['object_modified'],point=p['point'])
        if any(record[k]!=v for k,v in value.items()) or record['source_file']!=relative or record['origin_utc']!=p['origin_utc'] or record['object_modified']!=job['object_modified'] or record['latitude']!=m['latitude'] or record['longitude']!=m['longitude'] or record['spacing_degrees']!=p['grids'][job['resolution']]['spacing']:
            raise ValueError('Seasonal clock/physical conversion differs')
        distances[job['resolution']]=m['distance_km']
    if raw_hashes!=decoded['source_hashes']:raise ValueError('Decoded raw source hashes differ')
    daily=daily_summary([r for r in decoded['records'] if r['resolution']=='1p00'],target=p['target_date_kst'],origin=p['origin_utc'],hours=p['grids']['1p00']['hours'])
    if daily!=read(directory/'daily_forecast.json'):raise ValueError('Seasonal daily approximation differs')
    return dict(date=p['target_date_kst'],samples=len(records),grib_bytes=sum(j['bytes'] for j in jobs),
        archive_objects_before_cutoff=True,independent_binary_headers=True,grid_distances_km=distances)


def audit(directory):
    directory=Path(directory);p=read(directory/'protocol.json');plan=read(directory/'plan.json')
    if (p['version']!='gfs_seasonal_inputs_v1' or p['dates']!=[date(2025,m,15).isoformat() for m in range(1,13)] or p['fields']!=FIELDS or
        p['no_model_fit'] is not True or p['no_model_promotion'] is not True or p['new_blind_holdout'] is not False or p['pm_skill_evaluated'] is not False):raise ValueError('Seasonal registered scope differs')
    if set(p['grids'])!={'1p00','0p25'} or p['grids']['1p00']['spacing']!=1. or p['grids']['1p00']['hours']!=list(range(9,34,3)) or p['grids']['0p25']['spacing']!=.25 or p['grids']['0p25']['hours']!=[18]:
        raise ValueError('Registered spatial/time sampling differs')
    if plan['protocol_sha256']!=digest(directory/'protocol.json') or digest(directory/'definitions/collection-producer-v1.py')!=plan['producer_sha256'] or [c['date'] for c in plan['cases']]!=p['dates']:
        raise ValueError('Registered root source plan differs')
    cases=[]
    for c in plan['cases']:
        case=directory/'cases'/c['date']
        if digest(case/'plan.json')!=c['plan_sha256']:raise ValueError('Case source plan hash differs')
        result=audit_case(case,p)
        if result['grib_bytes']!=c['grib_bytes'] or result['samples']!=c['jobs']:raise ValueError('Case source counts differ')
        cases.append(result)
    size=sum(c['grib_bytes'] for c in cases)
    if size!=plan['total_grib_bytes'] or size>p['budgets']['total_grib_bytes']:raise ValueError('Seasonal download budget differs')
    return dict(version=p['version'],dates=len(cases),samples=sum(c['samples'] for c in cases),grib_bytes=size,cases=cases,
        value_replay_requires_isolated_decoder=True,operational_delivery_certified=False,pm_prediction_skill_evaluated=False,
        no_model_fit=True,no_model_promotion=True,policy_causality_validated=False)


def load(directory):
    directory=Path(directory);receipt=read(directory/'collection.json')
    files={p.relative_to(directory).as_posix():digest(p) for p in directory.rglob('*') if p.is_file() and p.name!='collection.json'}
    if files!=receipt['files']:raise ValueError('Seasonal collection is incomplete or changed; restore local raw payloads first')
    result=audit(directory)
    if result!=receipt['audit']:raise ValueError('Seasonal source admission replay differs')
    return result


def future_context(directory,target,cutoff=None):
    """Separate future-known numerical weather from observed lag covariates.

    The existing PM models must not receive a silently changed feature schema.
    This contract is for subsequent, separately registered model comparisons.
    """
    directory=Path(directory);load(directory);p=read(directory/'protocol.json')
    if target not in p['dates']:raise ValueError('No registered archived forecast for that date; do not substitute a nearby date')
    case=directory/'cases'/target;day=read(case/'daily_forecast.json');plan=read(case/'plan.json')
    deadline=target_window(target)[0] if cutoff is None else utc(cutoff)
    if deadline>target_window(target)[0]:raise ValueError('A next-day input cutoff must not extend into the target day')
    modified=max(utc(j['object_modified']) for j in plan['jobs'])
    if modified>deadline:raise ValueError('Archived forecast objects were not all stored by the requested cutoff')
    units={'temperature_c':'degC','dewpoint_c':'degC','pressure_hpa':'hPa','u10_ms':'m/s','v10_ms':'m/s','wind_speed_ms':'m/s','pblh_m':'m'}
    fields=[dict(name='gfs_future_'+field+'_'+statistic,value=value,unit=units[field],
        target_day_kst=target,observed=False,source_kind='archived_forecast',spatial_proxy=True)
        for field,stats in day['fields'].items() for statistic,value in stats.items()]
    return dict(version='future_weather_context_v1',target_day_kst=target,cutoff_utc=deadline.isoformat(),origin_utc=day['origin_utc'],
        last_archive_object_modified_utc=modified.isoformat(),archive_object_clock_passed=True,operational_delivery_certified=False,
        context_kind='future_known_numerical_weather',features=fields,point=p['point'],grid=day['grid'],
        temporal_method=day['method'],support='Shared Seoul reference-point grid proxy; not25district weather observations',
        collection_sha256=digest(directory/'collection.json'),pm_and_gas_publication_times_verified=False,
        supported_by_default_pm_model=False,no_model_promotion=True,policy_causality_validated=False)
