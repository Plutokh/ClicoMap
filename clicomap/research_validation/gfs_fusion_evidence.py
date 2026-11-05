"""Read-only physical admission of the registered two-grid morning snapshots."""
from hashlib import sha256
from datetime import timedelta
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .gfs_binary_headers import headers
from .gfs_forecast_inputs import FIELDS,admitted_value,inventory_ranges,target_window,utc,validate_range

ROOT=Path(__file__).resolve().parents[2]
EXPERIMENT=ROOT/'data/weather_fusion/2026-11-05/protocol.json'
BASE='https://noaa-gfs-bdp-pds.s3.amazonaws.com/'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def audit(directory):
    directory=Path(directory);p=read(directory/'protocol.json');plan=read(directory/'plan.json');experiment=read(EXPERIMENT)
    if (p['version']!='gfs_fusion_snapshots_v1' or p['experiment_protocol_sha256']!=digest(EXPERIMENT) or p['fields']!=FIELDS or
        p['dates']!=sorted({d for days in experiment['splits'].values() for d in days}) or p['no_model_fit'] is not True or p['no_model_promotion'] is not True):raise ValueError('Snapshot experiment scope differs')
    if set(p['grids'])!={'1p00','0p25'} or any(p['grids'][k]['spacing']!=v or p['grids'][k]['hours']!=[18] for k,v in [('1p00',1.),('0p25',.25)]):raise ValueError('Snapshot sampling differs')
    if plan['protocol_sha256']!=digest(directory/'protocol.json') or digest(directory/'definitions/collection-producer-v1.py')!=plan['producer_sha256'] or digest(directory/'definitions/inventory-producer-v1.py')!=p['old_collector_sha256']:
        raise ValueError('Snapshot producer/plan lineage differs')
    if [c['date'] for c in plan['cases']]!=p['dates']:raise ValueError('Registered dates changed')
    ns={'s':'http://s3.amazonaws.com/doc/2006-03-01/'};total=0;count=0;all_records={}
    for c in plan['cases']:
        case=directory/'cases'/c['date'];q=read(case/'protocol.json');frozen=read(case/'plan.json');decoded=read(case/'decoded.json')
        begin=target_window(c['date'])[0]
        if (digest(case/'plan.json')!=c['plan_sha256'] or frozen['protocol_sha256']!=digest(case/'protocol.json') or decoded['plan_sha256']!=c['plan_sha256'] or decoded['protocol_sha256']!=frozen['protocol_sha256'] or
            q['version']!='gfs_fusion_snapshot_case_v1' or utc(q['origin_utc'])!=begin-timedelta(hours=9) or utc(q['prediction_cutoff_utc'])!=begin or
            q['target_date_kst']!=c['date'] or q['grids']!=p['grids'] or q['fields']!=FIELDS or q['point']!=p['point']):raise ValueError('Snapshot case lineage differs')
        origin=utc(q['origin_utc']);jobs=[];source_hashes={}
        for grid in p['grids']:
            key=f'gfs.{origin:%Y%m%d}/{origin:%H}/atmos/gfs.t{origin:%H}z.pgrb2.{grid}.f018';stem=f'{grid}-f018';listing=case/'metadata'/(stem+'.xml');index=case/'metadata'/(stem+'.idx')
            for path,url in [(listing,BASE+'?list-type=2&prefix='+key+'&max-keys=5'),(index,BASE+key+'.idx')]:
                receipt=read(path.with_suffix(path.suffix+'.receipt.json'));h=digest(path);source_hashes[path.relative_to(case).as_posix()]=h
                if receipt['status']!=200 or receipt['url']!=url or receipt['sha256']!=h or receipt['bytes']!=path.stat().st_size:raise ValueError('Snapshot metadata receipt differs')
            matches=[o for o in ET.fromstring(listing.read_bytes()).findall('s:Contents',ns) if o.findtext('s:Key',namespaces=ns)==key]
            if len(matches)!=1:raise ValueError('Exact snapshot object absent')
            obj=matches[0];modified=obj.findtext('s:LastModified',namespaces=ns);size=int(obj.findtext('s:Size',namespaces=ns));etag=obj.findtext('s:ETag',namespaces=ns)
            if not origin<=utc(modified)<=utc(q['prediction_cutoff_utc']):raise ValueError('Snapshot object stored after cutoff')
            values=inventory_ranges(index.read_text(encoding='utf-8'),origin=q['origin_utc'],hour=18,total_bytes=size,max_message_bytes=p['budgets']['message_bytes'])
            jobs.extend(dict(resolution=grid,hour=18,key=key,field=field,object_modified=modified,object_bytes=size,etag=etag,**value) for field,value in values.items())
        if jobs!=frozen['jobs'] or source_hashes!=frozen['sources'] or len(jobs)!=12 or len(jobs)!=c['jobs'] or sum(j['bytes'] for j in jobs)!=c['grib_bytes'] or c['grib_bytes']>p['budgets']['case_grib_bytes']:
            raise ValueError('Snapshot index byte plan differs')
        records={(r['resolution'],r['field']):r for r in decoded['records']};raw_hashes={}
        if len(records)!=12 or len(decoded['records'])!=12:raise ValueError('Snapshot fields duplicated or missing')
        for j in jobs:
            name=f"raw/{j['resolution']}/f018/{j['field']}.grib2";path=case/name;r=read(path.with_suffix('.grib2.receipt.json'));raw=path.read_bytes();raw_hashes[name]=digest(path)
            if r['sha256']!=raw_hashes[name] or r['admitted'] is not True or r['downloaded_bytes']!=len(raw) or len(raw)!=j['bytes'] or r['etag']!=j['etag']:raise ValueError('Snapshot raw range differs')
            if r['url']!=BASE+j['key'] or r['request']!={'Range':f"bytes={j['offset']}-{j['end']}",'If-Match':j['etag'],'Accept-Encoding':'identity'}:raise ValueError('Snapshot exact-range request differs')
            validate_range(r['status'],r['content_range'],r['content_length'],start=j['offset'],end=j['end'],total=j['object_bytes'])
            record=records[(j['resolution'],j['field'])];m=record['metadata'];binary=headers(raw)
            if any(m[k]!=v for k,v in binary.items()):raise ValueError('Independent snapshot binary headers differ')
            value=admitted_value(j['field'],m,origin=q['origin_utc'],hour=18,target=c['date'],spacing=p['grids'][j['resolution']]['spacing'],object_modified=j['object_modified'],point=p['point'])
            if any(record[k]!=v for k,v in value.items()) or record['source_file']!=name or record['origin_utc']!=q['origin_utc'] or record['object_modified']!=j['object_modified'] or record['latitude']!=m['latitude'] or record['longitude']!=m['longitude'] or record['spacing_degrees']!=p['grids'][j['resolution']]['spacing']:
                raise ValueError('Snapshot physical conversion differs')
        if raw_hashes!=decoded['source_hashes']:raise ValueError('Snapshot decoded source hashes differ')
        total+=c['grib_bytes'];count+=len(jobs);all_records[c['date']]=decoded['records']
    if total!=plan['total_grib_bytes'] or total>p['budgets']['total_grib_bytes']:raise ValueError('Snapshot total budget differs')
    return dict(dates=len(all_records),samples=count,grib_bytes=total,independent_binary_headers=True,archive_clock_passed=True,operational_delivery_certified=False),all_records


def load(directory):
    directory=Path(directory);receipt=read(directory/'collection.json')
    files={p.relative_to(directory).as_posix():digest(p) for p in directory.rglob('*') if p.is_file() and p!=directory/'collection.json'}
    if files!=receipt['files']:raise ValueError('Fusion snapshot sources are incomplete or changed; restore local payloads')
    summary,records=audit(directory)
    if summary!=receipt['audit']:raise ValueError('Fusion snapshot admission differs')
    return summary,records
