"""Separate PM/known-weather inputs and labels for the registered experiment."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.pm_autoregressive import features as pm_features
from clicomap.research_validation.weather_fusion import snapshot_features,known_windows
from scripts.research.compare_pm_autoregressive import panel
from scripts.research.register_weather_fusion import DIRECTORY

WORK=ROOT/'tmp/planning/weather_fusion80';INPUT=ROOT/'data/gfs_fusion_inputs/2026-11-05'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


def pm():
    p=read(DIRECTORY/'protocol.json');raw,sources,dependencies=panel()
    ref=ROOT/'data/timestral_covariates/2026-11-04/raw_quantiles.parquet';old=pd.read_parquet(ref);thresholds=old.groupby('region').training_p80
    if not thresholds.nunique().eq(1).all():raise ValueError('Frozen district thresholds differ')
    threshold=thresholds.first().to_dict();regions=sorted(raw.sgg_code.unique());groups={};cache={}
    for region,frame in raw.groupby('sgg_code'):
        y=frame.set_index('date').pm25.reindex(pd.date_range(frame.date.min(),'2026-10-31'))
        cache[region]=(y,pm_features(y));groups[region]=regions.index(region)
    splits={**p['splits'],'diagnostic':p['diagnostic_previously_weather_inspected']};files={};counts={}
    if (WORK/'pm_preparation.json').exists():raise FileExistsError('Preserve PM inputs')
    for name,days in splits.items():
        keys=[];xs=[];contexts=[]
        for region in regions:
            y,feat=cache[region]
            for stamp in days:
                t=pd.Timestamp(stamp);past=pd.date_range(t-pd.Timedelta(days=96),t-pd.Timedelta(days=1));context=y.reindex(past).to_numpy(float)
                observed=y.loc[t]
                if not np.isfinite(observed) or not np.isfinite(context[-1]):continue
                keys.append(dict(region=region,date=stamp,observed=float(observed),previous=float(context[-1]),training_p80=float(threshold[region])))
                row=feat.loc[t].to_dict();row['region_index']=float(groups[region]);xs.append(row);contexts.append(context)
        directory=WORK/name;directory.mkdir(parents=True,exist_ok=True)
        pd.DataFrame(keys).to_parquet(directory/'keys.parquet',index=False);pd.DataFrame(xs).to_parquet(directory/'pm_features.parquet',index=False)
        np.save(directory/'pm.npy',np.asarray(contexts,dtype=np.float32))
        save(directory/'identity.json',[{k:r[k] for k in ('region','date')} for r in keys])
        for leaf in ('keys.parquet','pm_features.parquet','pm.npy','identity.json'):files[f'{name}/{leaf}']=digest(directory/leaf)
        counts[name]=dict(pairs=len(keys),dates=len({r['date'] for r in keys}),missing_requested_pairs=len(days)*len(regions)-len(keys))
    sources[ref.relative_to(ROOT).as_posix()]=digest(ref)
    save(WORK/'pm_preparation.json',dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),files=files,sources=sources,dependencies=dependencies,
        regions=regions,counts=counts,producer_sha256=digest(Path(__file__)),feature_contract_sha256=digest(ROOT/'clicomap/research_validation/pm_autoregressive.py')))
    print(json.dumps(counts),flush=True)


def station_history(p):
    from clicomap.data_access.ghcnh_reference import verified_archive
    from clicomap.planning.ghcnh_reference import decode
    manifest,_=verified_archive(ROOT);sources={};paths=[]
    for year in p['station_context']['reused_years']:
        source=[s for s in manifest['source_files'] if s['path'].endswith(f'KSI0000RKSL-{year}.psv')]
        if len(source)!=1:raise ValueError('Expected frozen hourly source')
        paths.append(ROOT/source[0]['path'])
    fresh=INPUT/'station/GHCNh_KSI0000RKSL_2026.psv';receipt=read(fresh.with_suffix('.psv.receipt.json'))
    if receipt['status']!=200 or receipt['url']!=p['station_context']['new_url'] or receipt['sha256']!=digest(fresh):raise ValueError('Fresh hourly source receipt differs')
    paths.append(fresh);values={};status={}
    for path in paths:
        sources[path.relative_to(ROOT).as_posix()]=digest(path)
        with path.open(encoding='utf-8-sig',newline='') as f:
            for row in csv.DictReader(f,delimiter='|'):
                if row['STATION']!='KSI0000RKSL':raise ValueError('Station identifier differs')
                if not row['DATE'].endswith('T00:00:00'):continue
                stamp=pd.Timestamp(row['DATE'][:10]);entry=values.setdefault(stamp,{field:[] for field in ('temperature_c','wind_speed_ms')})
                for field,prefix in [('temperature_c','temperature'),('wind_speed_ms','wind_speed')]:
                    attrs=dict(raw=row[prefix],qc=row[prefix+'_Quality_Code'],measurement=row[prefix+'_Measurement_Code'],source=row[prefix+'_Source_Code'],source_station=row[prefix+'_Source_Station_ID'],report=row[prefix+'_Report_Type'])
                    result=decode(attrs,field,p['station_context']['source_station']);label=field+'/'+result['status'];status[label]=status.get(label,0)+1
                    if result['status']=='accepted':entry[field].append(result['value'])
    frame=pd.DataFrame({stamp:{field:v[0] if len(v)==1 else np.nan for field,v in fields.items()} for stamp,fields in values.items()}).T.sort_index()
    frame.index=pd.DatetimeIndex(frame.index);return frame,sources,status


def weather():
    from clicomap.research_validation.gfs_fusion_evidence import load
    from clicomap.research_validation.gfs_seasonal_inputs import load as old_seasons
    from clicomap.research_validation.gfs_case_evidence import load as old_case
    p=read(DIRECTORY/'protocol.json');prep=read(WORK/'pm_preparation.json')
    if prep['protocol_sha256']!=digest(DIRECTORY/'protocol.json'):raise ValueError('Experiment protocol changed')
    if (WORK/'weather_preparation.json').exists():raise FileExistsError('Preserve prepared weather inputs')
    audit,records=load(INPUT);source_hashes={str((INPUT/'collection.json').relative_to(ROOT)):digest(INPUT/'collection.json')}
    seasons=ROOT/'data/gfs_seasonal_inputs/2026-11-05';old_seasons(seasons)
    for day in p['diagnostic_previously_weather_inspected']:
        if day=='2026-05-02':
            case=ROOT/'data/gfs_forecast_case/2026-11-04';old_case(case)
        else:case=seasons/'cases'/day
        records[day]=[r for r in read(case/'decoded.json')['records'] if r['hour']==18]
    for path in [seasons/'collection.json',ROOT/'data/gfs_forecast_case/2026-11-04/collection.json']:source_hashes[path.relative_to(ROOT).as_posix()]=digest(path)
    future=pd.DataFrame({day:snapshot_features(day,rows) for day,rows in records.items()}).T
    future.index=pd.to_datetime(future.index);history,sources,status=station_history(p);source_hashes.update(sources)
    files={};counts={}
    for name in prep['counts']:
        path=WORK/name/'keys.parquet'
        if digest(path)!=prep['files'][name+'/keys.parquet']:raise ValueError('PM identity changed')
        keys=pd.read_parquet(path);days=pd.to_datetime(keys.date);unique=days.drop_duplicates();ids=pd.Index(unique).get_indexer(days)
        sampled=future.loc[days].reset_index(drop=True);sampled.to_parquet(WORK/name/'nwp_features.parquet',index=False)
        files[name+'/nwp_features.parquet']=digest(WORK/name/'nwp_features.parquet')
        for variant in ('timestral_known_coarse','timestral_known_fine','timestral_known_both','timestral_known_fine_delay48'):
            spec=p['models'][variant];x=known_windows(history,unique,future,spec['weather'],delay_hours=spec['past_delay_hours'])[ids]
            target=WORK/name/(variant+'.npy');np.save(target,x);files[name+'/'+target.name]=digest(target)
            counts[name+'/'+variant]=dict(shape=list(x.shape),missing_past=int(np.isnan(x[:,:,:-1]).sum()),missing_future=int(np.isnan(x[:,:,-1]).sum()))
    future.rename_axis('date').to_parquet(WORK/'future_features.parquet');history.rename_axis('date').to_parquet(WORK/'station_history.parquet')
    for leaf in ('future_features.parquet','station_history.parquet'):files[leaf]=digest(WORK/leaf)
    save(WORK/'weather_preparation.json',dict(protocol_sha256=digest(DIRECTORY/'protocol.json'),pm_preparation_sha256=digest(WORK/'pm_preparation.json'),files=files,sources=source_hashes,
        counts=counts,station_qualification=status,producer_sha256=digest(Path(__file__)),feature_contract_sha256=digest(ROOT/'clicomap/research_validation/weather_fusion.py'),input_audit=audit))
    print('Prepared future-known weather for all registered splits; no fitting or outer scores',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['pm','weather']);args=parser.parse_args();globals()[args.stage]()
