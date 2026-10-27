"""Reuse frozen CDS ZIPs into auditable UTC-day panels; no network or CDS writes.

Run with --output tmp/planning/weather_clock_intake/candidate. Existing candidate
files must match byte-for-byte. Installation is a separate reviewed file copy.
"""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import numpy as np
import pandas as pd
from netCDF4 import Dataset
from clicomap.pipeline import era5_cds as frozen
from clicomap.pipeline.era5_collect import request_for
from clicomap.planning.weather_clock import CONTRACT, fingerprint

FOLDER=Path('data/weather_clock/2026-10-26')
MONTHS=('2019-12','2020-01','2020-02','2020-12','2021-01','2021-02','2021-12','2022-01','2022-02','2022-12','2023-01','2023-02','2024-01','2025-01')


def entry(path, key, **extra):
    path=Path(path)
    return dict(id=key,path=path.relative_to(ROOT).as_posix(),bytes=path.stat().st_size,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),**extra)


def save(path, value):
    raw=(json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists() and path.read_bytes()!=raw:raise ValueError(f'Existing candidate differs: {path}')
    path.write_bytes(raw)


def regional(hourly, weights):
    converted={};masks={};profiles={}
    for short,(name,units,factor,offset,(lo,hi)) in frozen.VARIABLES.items():
        values=hourly.values[short].reshape(len(hourly.times),-1)*factor+offset
        finite=np.isfinite(values);valid=finite & (values>=lo) & (values<=hi)
        profiles[short]=dict(native_cells=values.size,nonfinite=int((~finite).sum()),out_of_range=int((finite & ~valid).sum()),
            converted_min=float(values[finite].min()) if finite.any() else None,converted_max=float(values[finite].max()) if finite.any() else None,
            native_unit=units,converted_field=name)
        converted[name]=values;masks[name]=valid
    converted['wind_speed_mean_ms']=np.hypot(converted['u10_ms'],converted['v10_ms'])
    masks['wind_speed_mean_ms']=masks['u10_ms'] & masks['v10_ms']
    output={}
    for field,values in converted.items():
        good=(weights @ (~masks[field]).astype(float).T).T==0
        result=(weights @ np.where(masks[field],values,0.).T).T;result[~good]=np.nan
        output[field]=result
    return output,profiles


def build(output, definitions):
    output=Path(output);rawdir=output/'raw';rawdir.mkdir(parents=True,exist_ok=True)
    sources=[];dependencies=[];panels=[];profiles=[];all_times=[];all_values={};grid=None;geo=frozen.boundaries()
    day_hashes={region:{} for region in geo.sgg_code}
    for name in ('era5_documentation','era5_time_definitions'):
        original=Path(definitions)/(name+'.html');proof=json.loads(original.with_name(original.name+'.source.json').read_text('utf-8'))
        if proof['sha256']!=hashlib.sha256(original.read_bytes()).hexdigest() or proof['status']!=200:raise ValueError('Definition receipt differs')
        target=rawdir/original.name
        if target.exists() and target.read_bytes()!=original.read_bytes():raise ValueError('Definition already differs')
        shutil.copyfile(original,target)
        sources.append(dict(proof,path=(FOLDER/'raw'/target.name).as_posix()))
    for month in MONTHS:
        period=pd.Period(month,freq='M');path=frozen.month_path(frozen.RAW,period);receipt=path.with_suffix('.collection.json')
        metadata=json.loads(receipt.read_text('utf-8'));item=entry(path,'era5_'+month,month=month)
        # The intake verified request/receipt format; independently recheck bytes here.
        if (metadata.get('state')!='verified' or metadata.get('sha256')!=item['sha256'] or metadata.get('size_bytes')!=item['bytes'] or
            metadata.get('dataset')!='reanalysis-era5-single-levels' or
            metadata.get('request')!=request_for(period.year,period.month,range(1,period.days_in_month+1))):
            raise ValueError('Existing CDS collection receipt differs: '+month)
        item.update(acquisition='preexisting_local_cds_archive',retrieved_at=metadata.get('retrieved_at'),request=metadata['request'])
        sources.append(item);dependencies.append(entry(receipt,'collection_'+month))
        kinds={};members={}
        with zipfile.ZipFile(path) as archive:
            for member in archive.namelist():
                with Dataset('clock-memory',mode='r',memory=archive.read(member)) as nc:
                    for short in frozen.VARIABLES:
                        if short in nc.variables:
                            kind=getattr(nc.variables[short],'GRIB_stepType',None)
                            if kind!=('accum' if short=='tp' else 'instant'):raise ValueError('Unexpected stepType')
                            kinds[short]=kind;members[short]=member
        hourly=frozen.read_archive(path)
        expected=pd.date_range(period.start_time,(period+1).start_time,freq='h',inclusive='left')
        if not hourly.times.equals(expected):raise ValueError('Incomplete UTC month')
        if (not np.array_equal(hourly.lat,np.arange(32,39.001,.25)) or
            not np.array_equal(hourly.lon,np.arange(124,132.001,.25))):raise ValueError('Requested grid differs')
        if grid is None:
            weights,coverage=frozen.area_weights(geo,hourly.lat,hourly.lon)
            grid=dict(latitude=hourly.lat.tolist(),longitude=hourly.lon.tolist(),order='ascending_latitude_then_longitude',regions={})
            for n,region in enumerate(geo.sgg_code):
                row=weights.getrow(n)
                grid['regions'][region]=dict(coverage=coverage[n],cells=[dict(flat_index=int(c),latitude=float(hourly.lat[c//len(hourly.lon)]),longitude=float(hourly.lon[c%len(hourly.lon)]),weight=float(w)) for c,w in zip(row.indices,row.data)])
            save(rawdir/'weights.json',grid)
        elif grid['latitude']!=hourly.lat.tolist() or grid['longitude']!=hourly.lon.tolist():raise ValueError('Native grid changed')
        values,profile=regional(hourly,weights)
        profiles.append(dict(source_id=item['id'],utc_hours=len(expected),native_grid_cells=len(hourly.lat)*len(hourly.lon),
            region_count=len(geo),variables=profile,step_types=kinds,members=members,crc_verified=True))
        records=[]
        for d in range(period.days_in_month):
            for n,region in enumerate(geo.sgg_code):
                record=dict(region=region,utc_date=f'{month}-{d+1:02}',source_id=item['id'],source_time_offset=d*24,
                    values={f:[None if not np.isfinite(x) else float(x) for x in v[d*24:(d+1)*24,n]] for f,v in values.items()})
                records.append(record)
                day_hashes[region][record['utc_date']]=fingerprint(record)
        target=rawdir/('era5_'+month+'.parquet');temporary=target.with_suffix('.candidate.parquet')
        pd.DataFrame(records).to_parquet(temporary,index=False,compression='zstd')
        if target.exists() and target.read_bytes()!=temporary.read_bytes():raise ValueError('Existing panel differs')
        temporary.replace(target)
        panels.append(dict(id=item['id'],path=(FOLDER/'raw'/target.name).as_posix(),bytes=target.stat().st_size,
            sha256=hashlib.sha256(target.read_bytes()).hexdigest(),rows=len(records)))
        all_times.append(hourly.times)
        for f,v in values.items():all_values.setdefault(f,[]).append(v)
        print(json.dumps(dict(month=month,rows=len(records),invalid=sum(p['nonfinite']+p['out_of_range'] for p in profile.values()))),flush=True)
    times=all_times[0].append(all_times[1:]);joined={f:np.concatenate(v) for f,v in all_values.items()}
    reconciliations=[]
    for month in MONTHS:
        period=pd.Period(month,freq='M');path=frozen.OUTPUT/f'era5_sgg_daily_kst_{period.year}_{period.month:02}.csv'
        dependencies.append(entry(path,'daily_'+month));frame=pd.read_csv(path,dtype={'sgg_code':str,'date':str})
        checked=0;skipped=0;max_error=0.
        for stamp,part in frame.groupby('date',sort=True):
            expected=pd.date_range(pd.Timestamp(stamp)-pd.Timedelta(hours=8),periods=24,freq='h');indices=times.get_indexer(expected)
            if (indices<0).any():skipped+=len(part);continue
            part=part.set_index('sgg_code').reindex(geo.sgg_code)
            for f,v in joined.items():
                values=v[indices];reduced=values.sum(axis=0)/(1 if f=='precipitation_mm' else 24)
                quantized=np.array([float(f'{x:.8f}') for x in reduced]);old=part[f].to_numpy(dtype=float)
                good=np.isfinite(quantized)&np.isfinite(old)
                if not np.array_equal(np.isfinite(quantized),np.isfinite(old)):raise ValueError('Daily missingness changed')
                errors=np.abs(quantized[good]-old[good]);max_error=max(max_error,float(errors.max()) if len(errors) else 0.)
                if (errors>1.01e-8).any():raise ValueError(f'Daily reconciliation mismatch {stamp} {f}')
                checked+=int(good.sum())
        reconciliations.append(dict(month=month,compared_variable_cells=checked,skipped_region_days_missing_boundary_utc=skipped,max_abs_quantized_difference=max_error))
    dependencies.extend(entry(ROOT/p,key) for key,p in {
        'boundary':'clicomap/data/static/sgg.geojson','base_weather_daily':'clicomap/data/processed/weather_sgg_daily.parquet',
        'frozen_era5_reader':'clicomap/pipeline/era5_cds.py','frozen_common':'clicomap/pipeline/common.py',
        'frozen_collection_contract':'clicomap/pipeline/era5_collect.py',
        'producer':'scripts/research/build_weather_clock.py'}.items())
    weightpath=rawdir/'weights.json';panels.append(dict(id='weights',path=(FOLDER/'raw'/'weights.json').as_posix(),
        bytes=weightpath.stat().st_size,sha256=hashlib.sha256(weightpath.read_bytes()).hexdigest(),rows=len(geo)))
    native_grid={k:grid[k] for k in ('latitude','longitude','order')}
    regional_checksums={region:fingerprint(dict(region=region,native_grid=native_grid,region_weights=grid['regions'][region],region_day_sha256=hashes)) for region,hashes in day_hashes.items()}
    validation=dict(version=1,contract=CONTRACT,sources=sources,dependencies=dependencies,panels=panels,profiles=profiles,
        daily_reconciliation=reconciliations,all_months_equal=True,quantized_daily_tolerance=1.01e-8,
        numeric_profile_complete=True,field_policy_effect_validated=False,regional_checksums=regional_checksums)
    save(output/'validation.json',validation);validationpath=output/'validation.json'
    save(output/'source_manifest.json',dict(version=1,contract=CONTRACT,sources=sources,dependencies=dependencies,panels=panels,regional_checksums=regional_checksums,
        validation=dict(path=(FOLDER/'validation.json').as_posix(),sha256=hashlib.sha256(validationpath.read_bytes()).hexdigest())))
    print(json.dumps(dict(months=len(MONTHS),regions=len(geo),rows=sum(p['rows'] for p in panels if p['id']!='weights'),
        compared_variable_cells=sum(r['compared_variable_cells'] for r in reconciliations),all_months_equal=True)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--definitions',type=Path,required=True)
    args=parser.parse_args();build(args.output,args.definitions)
