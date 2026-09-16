"""Resumable ADS GFAS regional collection; explicit local ADS config only.

No CDS fallback, secret-bearing logs, policy model mutation, or GFAS v1.4 mixing.
Default action plans only. One worker; saved job IDs prevent duplicate submission.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import time

import numpy as np
import pandas as pd
import xarray as xr
import yaml

from .common import DATA, fingerprint, write_json, boundaries
from . import common, gfas
from .gfas import VARIABLES, polygon_weights, aggregate_flux

RAW = DATA / 'raw/model_improvement_2026-09-12/gfas/regional'
# New conversion version preserves the six strict-v1 outputs and their code hashes.
OUT = DATA / 'processed/gfas_v12/regional_v2'
API = 'https://ads.atmosphere.copernicus.eu/api'
DATASET = 'cams-global-fire-emissions-gfas'
AREA = [45,110,25,135]  # N/W/S/E; native 0.1 degree cell centres remain unchanged.
BASE_VARIABLES = ['altitude_of_plume_top', 'mean_altitude_of_maximum_injection',
                  'wildfire_flux_of_particulate_matter_d_2_5_µm']
MIN_DATE, MAX_DATE = pd.Timestamp('2017-12-30'), pd.Timestamp('2025-12-03')


def request_for(start, end):
    first, last = pd.Timestamp(start), pd.Timestamp(end)
    if (first < MIN_DATE or last > MAX_DATE or first > last
            or first != first.normalize() or last != last.normalize()
            or first.tz is not None or last.tz is not None):
        raise ValueError('Unsupported GFAS v1.2 date range')
    if first < pd.Timestamp('2018-07-01') <= last:
        raise ValueError('Split requests at the plume-bottom availability boundary')
    variables = BASE_VARIABLES.copy()
    if first >= pd.Timestamp('2018-07-01'):
        variables.append('altitude_of_plume_bottom')
    return {'variable':variables,'date':[f'{first:%Y-%m-%d}/{last:%Y-%m-%d}'],
            'data_format':'netcdf','area':AREA.copy()}


def jobs(start='2018-01-01', end='2025-12-03'):
    first, last = pd.Timestamp(start), pd.Timestamp(end)
    if first > last or first < MIN_DATE or last > MAX_DATE:
        raise ValueError('Unsupported collection range')
    result = []
    for period in pd.period_range(first,last,freq='M'):
        a, b = max(first,period.start_time), min(last,period.end_time.normalize())
        result.append((f'{a:%Y-%m-%d}_{b:%Y-%m-%d}',request_for(a,b)))
    return result


def make_client():
    import cdsapi
    config = yaml.safe_load((Path.home()/'.adsapirc.txt').read_text(encoding='utf-8-sig'))
    if not isinstance(config,dict) or str(config.get('url','')).strip().rstrip('/') != API:
        raise ValueError('ADS configuration must use the official ADS API endpoint')
    key = config.get('key')
    if not isinstance(key,str) or not key.strip():
        raise ValueError('ADS key is missing')
    logging.disable(logging.CRITICAL)
    return cdsapi.Client(url=API,key=key.strip(),wait_until_complete=False,
                         debug=False,quiet=True,progress=False,delete=False,
                         timeout=60,retry_max=3,sleep_max=10)


def atomic_json(path, value):
    temp = path.with_suffix(path.suffix+'.part')
    write_json(temp,value)
    temp.replace(path)


@contextmanager
def collection_lock():
    """OS lock releases on crash/reboot; never delete a guessed stale process."""
    RAW.mkdir(parents=True,exist_ok=True)
    with (RAW/'collector.lock').open('a+b') as stream:
        if stream.tell() == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(stream,fcntl.LOCK_UN)


def regional_contract(ds, request):
    first,last = request['date'][0].split('/')
    expected_request = request_for(first,last)
    if request != expected_request:
        raise ValueError('Unrecognized regional request')
    dates = pd.date_range(first,last)
    if not pd.DatetimeIndex(ds.valid_time.values).equals(dates+pd.Timedelta(days=1)):
        raise ValueError('Unexpected period-end date convention')
    for axis,expected in [('latitude',44.95-np.arange(200)*.1),
                          ('longitude',110.05+np.arange(250)*.1)]:
        actual = ds[axis].values
        if actual.shape != expected.shape or not np.allclose(actual,expected,atol=1e-7,rtol=0):
            raise ValueError('Area extraction changed native coordinates: '+axis)
    names = set(VARIABLES)
    if first < '2018-07-01':
        names.remove('apb')
    # ADS can omit requested plume-bottom even after its documented start date
    # (observed for July 2018). It is optional diagnostic metadata, never a
    # required PM predictor. All other requested fields remain mandatory.
    if not (names - {'apb'}) <= set(ds.data_vars) <= names:
        raise ValueError('Unexpected variables for the requested period')
    checks = {}
    for name in sorted(ds.data_vars):
        arr = ds[name]
        param,unit = VARIABLES[name]
        if (arr.dims != ('valid_time','latitude','longitude') or arr.attrs.get('GRIB_paramId') != param
                or arr.attrs.get('units') != unit or arr.attrs.get('GRIB_stepType') != 'avg'):
            raise ValueError('Unexpected GFAS metadata: '+name)
        a = arr.values
        checks[name] = {'missing':int(np.isnan(a).sum()),'negative':int((a<0).sum()),
                        'infinite':int(np.isinf(a).sum()),'positive':int((a>0).sum())}
        if checks[name]['negative'] or checks[name]['infinite']:
            raise ValueError('Invalid GFAS values: '+name)
    return dates,checks


def verify(path, request):
    with xr.open_dataset(path) as ds:
        dates,checks = regional_contract(ds,request)
    return {**fingerprint(path),'days':len(dates),'checks':checks}


def fetch(tag, request, client):
    RAW.mkdir(parents=True,exist_ok=True)
    path, state_path = RAW/f'gfas_{tag}.nc', RAW/f'gfas_{tag}.collection.json'
    state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
    if state and (state.get('request') != request or state.get('dataset') != DATASET):
        raise ValueError('Saved request differs; refusing overwrite')
    if path.exists():
        if not state.get('sha256') or verify(path,request)['sha256'] != state['sha256']:
            raise ValueError('Existing archive has missing/mismatched provenance')
        return state
    if state.get('state') == 'submission_uncertain' and not state.get('request_id'):
        raise RuntimeError('Uncertain submission: inspect ADS requests before retrying')
    if state.get('request_id'):
        remote = client.client.get_remote(state['request_id'])
    else:
        state = {'dataset':DATASET,'request':request,'state':'submission_uncertain'}
        atomic_json(state_path,state)
        remote = client.retrieve(DATASET,request)
        state.update(request_id=remote.request_id,state='submitted',
                     submitted_at=pd.Timestamp.now(tz='UTC').isoformat())
        atomic_json(state_path,state)
    last_status = None
    while True:
        status = remote.status
        if status != last_status:
            print(f'{tag}: {status}',flush=True)
            state['state'] = status
            atomic_json(state_path,state)
            last_status = status
        if status == 'successful':
            break
        if status not in ('accepted','running'):
            raise RuntimeError('ADS request did not succeed; inspect saved request ID')
        time.sleep(10)
    temporary = path.with_suffix('.nc.part')
    result = remote.get_results()
    if result.content_length > 100*1024*1024:
        raise ValueError('Regional request unexpectedly exceeds the 100 MiB safety cap')
    # The SDK restarts an incomplete transfer; the remote job ID is still reused.
    reused_transfer = temporary.exists() and temporary.stat().st_size == result.content_length
    if not reused_transfer:
        result.download(str(temporary))
    checked = verify(temporary,request)
    if path.exists():
        raise FileExistsError('Concurrent output found; both files retained')
    temporary.replace(path)
    state.update({**checked,'source_file':fingerprint(path)['source_file'],
                  'state':'verified',
                  'retrieved_at':None if reused_transfer else pd.Timestamp.now(tz='UTC').isoformat(),
                  'verified_at':pd.Timestamp.now(tz='UTC').isoformat(),
                  'reused_complete_transfer':reused_transfer})
    atomic_json(state_path,state)
    print(f'{tag}: verified ({path.stat().st_size} bytes)',flush=True)
    return state


def convert(tag, request, state, geometry_cache):
    OUT.mkdir(parents=True,exist_ok=True)
    source = RAW/f'gfas_{tag}.nc'
    target, meta_path = OUT/f'gfas_{tag}_sgg_utc.csv',OUT/f'gfas_{tag}_quality.json'
    code_hash = fingerprint(__file__)['sha256']
    helper_hashes = {name:fingerprint(module.__file__)['sha256'] for name,module in [('gfas',gfas),('common',common)]}
    if target.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
        if (meta.get('source_sha256') == state['sha256'] and meta.get('code_sha256') == code_hash
                and meta.get('helper_hashes') == helper_hashes
                and meta.get('boundary_sha256') == geometry_cache[4]
                and fingerprint(target)['sha256'] == meta['csv']['sha256']):
            return meta
        raise ValueError('Existing conversion changed; use a new output version')
    if target.exists():
        raise FileExistsError('Partial conversion: inspect output before retrying')
    geo,weights,areas,coverage,_ = geometry_cache
    with xr.open_dataset(source) as ds:
        dates,checks = regional_contract(ds,request)
        korea = ds.pm2p5fire.sel(latitude=slice(39,32),longitude=slice(124,132)).values
        frames = []
        for index,day in enumerate(dates):
            mean,mass = aggregate_flux(korea[index],weights,areas)
            frames.append(pd.DataFrame({'sgg_code':geo.sgg_code.values,
                'emission_date_utc':day.strftime('%Y-%m-%d'),
                'period_end_utc':(day+pd.Timedelta(days=1)).strftime('%Y-%m-%dT00:00:00Z'),
                'earliest_kst_midnight_target_date':(day+pd.Timedelta(days=2)).strftime('%Y-%m-%d'),
                'pm25_flux_kg_m2_s':mean,'pm25_emission_kg_utc_day':mass,
                'complete_spatial_coverage':np.isfinite(mean)}))
        frame = pd.concat(frames,ignore_index=True)
        active = ds.pm2p5fire.values > 0
        zero_heights = {v:int((active & (ds[v].values==0)).sum()) for v in ds.data_vars if v!='pm2p5fire'}
    temp = target.with_suffix('.csv.part')
    frame.to_csv(temp,index=False,encoding='utf-8-sig')
    temp.replace(target)
    meta = {'request_id':state['request_id'],'source_sha256':state['sha256'],
            'request':request,'code_sha256':code_hash,'helper_hashes':helper_hashes,'boundary_sha256':geometry_cache[4],
            'days':len(dates),'district_rows':len(frame),'checks':checks,
            'missing_district_flux_rows':int(frame.pm25_flux_kg_m2_s.isna().sum()),
            'positive_flux_zero_heights':zero_heights,'height_datum_verified':False,
            'plume_bottom_unavailable':'apb' not in checks,
            'requested_but_absent_variables':(['apb'] if 'altitude_of_plume_bottom' in request['variable'] and 'apb' not in checks else []),
            'min_polygon_coverage':min(coverage),'csv':fingerprint(target),
            'operational_availability_validated':False,'model_updated':False,
            'time_convention':'UTC mean period end, not KST. Nominal input eligibility D+2; actual publication times unavailable.'}
    atomic_json(meta_path,meta)
    return meta


def geometry():
    geo = boundaries()
    weights,areas,coverage = polygon_weights(geo,38.95-np.arange(70)*.1,124.05+np.arange(80)*.1)
    return geo,weights,areas,coverage,fingerprint(DATA/'static/sgg.geojson')['sha256']


def pilot(client):
    tag = '2025-03-26_2025-03-26'
    request = request_for('2025-03-26','2025-03-26')
    state = fetch(tag,request,client)
    prior = DATA/'processed/gfas_v12/gfas_2025-03-26_2025-03-26_east_asia.nc'
    with xr.open_dataset(prior) as global_crop, xr.open_dataset(RAW/f'gfas_{tag}.nc') as regional:
        for axis in ('valid_time','latitude','longitude'):
            np.testing.assert_allclose(global_crop[axis].values.astype('float64'),regional[axis].values.astype('float64'),rtol=0,atol=1e-7)
        for name in VARIABLES:
            np.testing.assert_array_equal(global_crop[name].values,regional[name].values)
    proof = {'regional_sha256':state['sha256'],'global_crop_sha256':fingerprint(prior)['sha256'],
             'checked_at':pd.Timestamp.now(tz='UTC').isoformat(),
             'all_four_variables_exact':True,'native_coordinates_preserved':True}
    atomic_json(RAW/'pilot_comparison.json',proof)
    print('Regional extraction matches the prior global crop exactly.',flush=True)


def run_plan(plan, start, end, client):
    proof = json.loads((RAW/'pilot_comparison.json').read_text(encoding='utf-8'))
    if proof.get('all_four_variables_exact') is not True:
        raise ValueError('Regional extraction must pass pilot comparison first')
    prior = DATA/'processed/gfas_v12/gfas_2025-03-26_2025-03-26_east_asia.nc'
    if (fingerprint(RAW/'gfas_2025-03-26_2025-03-26.nc')['sha256'] != proof['regional_sha256']
            or fingerprint(prior)['sha256'] != proof['global_crop_sha256']):
        raise ValueError('Pilot evidence changed')
    geo = geometry()
    completed = []
    progress = {'start':start,'end':end,'planned_months':len(plan),
                'completed_months':0,'completed':completed,'state':'running',
                'pid':os.getpid(),'model_updated':False}
    def save_progress():
        progress['updated_at'] = pd.Timestamp.now(tz='UTC').isoformat()
        atomic_json(OUT/'collection_progress.json',progress)
    save_progress()
    try:
        for i,(tag,request) in enumerate(plan):
            progress.update(current_tag=tag,current_stage='fetch')
            save_progress()
            state = fetch(tag,request,client)
            progress['current_stage'] = 'convert'
            save_progress()
            meta = convert(tag,request,state,geo)
            completed.append({'tag':tag,'rows':meta['district_rows'],'bytes':state['size_bytes']})
            progress['completed_months'] = len(completed)
            save_progress()
            print(f'Completed {i+1}/{len(plan)} months: {tag}',flush=True)
        combined = pd.concat([pd.read_csv(OUT/f'gfas_{tag}_sgg_utc.csv',dtype={'sgg_code':str})
                              for tag,_ in plan],ignore_index=True)
        expected_dates = pd.date_range(start,end).strftime('%Y-%m-%d')
        if (combined.duplicated(['sgg_code','emission_date_utc']).any()
                or len(combined) != len(geo[0])*len(expected_dates)
                or set(combined.emission_date_utc) != set(expected_dates)):
            raise ValueError('Combined district/date coverage is incomplete')
        target = OUT/f'gfas_sgg_utc_{start}_{end}.csv'
        temp = target.with_suffix('.csv.part')
        combined.to_csv(temp,index=False,encoding='utf-8-sig')
        if target.exists():
            if fingerprint(target)['sha256'] != fingerprint(temp)['sha256']:
                raise FileExistsError('Combined output changed; both versions retained')
            # Identical recomputation; retain the harmless temporary rather than delete.
        else:
            temp.replace(target)
        progress.update(state='complete',current_stage='complete',total_rows=len(combined),combined=fingerprint(target),
                        missing_flux_rows=int(combined.pm25_flux_kg_m2_s.isna().sum()))
        save_progress()
    except Exception:
        progress['state'] = 'stopped'
        save_progress()
        raise


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action',choices=['plan','pilot','run'])
    parser.add_argument('--start',default='2018-01-01')
    parser.add_argument('--end',default='2025-12-03')
    args = parser.parse_args()
    plan = jobs(args.start,args.end)
    if args.action == 'plan':
        print(json.dumps({'months':len(plan),'start':args.start,'end':args.end,'area':AREA,
                          'first_request':plan[0][1],'last_request':plan[-1][1]}))
        return
    try:
        with collection_lock():
            client = make_client()
            if args.action == 'pilot':
                pilot(client)
                return
            run_plan(plan,args.start,args.end,client)
    except Exception as error:
        # Never print SDK exceptions that may embed token-bearing headers/URLs.
        print(json.dumps({'status':'stopped','error_type':type(error).__name__,
                          'http_status':getattr(getattr(error,'response',None),'status_code',None),
                          'details':'Inspect saved request state and local configuration; sensitive details suppressed.'}),flush=True)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
