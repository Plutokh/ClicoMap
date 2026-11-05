"""Collect official weather/gas context, keeping old research sources frozen."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from hashlib import sha256
import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import threading

import numpy as np
import pandas as pd
import requests

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.forecast_covariates import STATION,MEANS,GASES,ssod_observations,ssod_for_kst_days,seoul_gas_observations

BUNDLE=ROOT/'data/forecast_covariates/2026-11-04'
DISCOVERY=ROOT/'tmp/planning/covariates69/source-discovery'
GAS_SOURCE=ROOT/'data/seoul_daily_holdout/2026-11-04'
LOCAL=threading.local()


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def register():
    BUNDLE.mkdir(parents=True,exist_ok=True)
    if (BUNDLE/'protocol.json').exists():raise FileExistsError('Preserve the registered intake')
    save(BUNDLE/'protocol.json',dict(version='forecast_observed_covariates_v1',registered_at=datetime.now(timezone.utc).isoformat(),
        ssod=dict(dataset='NOAA/NCEI SSODv2',station=STATION,name='SEOUL CITY',years=list(range(2018,2027)),
            unit_schema='native SI:degC,hPa,m/s,mm; never legacy GSOD Fahrenheit/knots conversion',
            mean_qualification='Published means with4..24 reported observations; not a24-hour-completeness claim',
            daily_clock='UTC00:00 inclusive to next00:00 exclusive',publication_delay_scenarios_hours=[0,48],publication_time_verified=False,
            geography='One station reference shared across Seoul; not25 district weather stations',
            rain='Only D/F/G/24 codes admitted as complete24h accumulation; H/I not fabricated zeros'),
        gases=dict(pollutants=list(GASES),months_2026=list(range(1,11)),source='https://cleanair.seoul.go.kr/statistics/period/day',
            source_unit='ppm',output_units={p:values[1] for p,values in GASES.items()},hourly_completeness_verified=False,
            historical_reuse='Frozen AirKorea2018-2025 >=18hour station means; original predictor date restored by-1KSTday',
            overlap='Compare JanFeb2026 separately against existing hourly-derived gas reference; no automatic correction'),
        model_scope='Inputs for next-day forecast research only; no new forecast fit or policy-causal coefficients in this intake',
        no_model_promotion=True,outer_forecast_periods_previously_inspected=True))


def fetch(url,path,*,request=None):
    path.parent.mkdir(parents=True,exist_ok=True);receipt_path=path.with_suffix(path.suffix+'.receipt.json')
    if path.exists() and receipt_path.exists():
        receipt=read(receipt_path)
        if receipt['url']!=url or receipt.get('request')!=request or receipt['sha256']!=digest(path):raise ValueError('Existing source differs')
        if receipt['status']==200:return
        raise ValueError('Preserve failed HTTP response for review: '+str(path))
    if request is None:response=requests.get(url,timeout=30)
    else:
        if not hasattr(LOCAL,'seoul'):
            from scripts.research.collect_seoul_daily_holdout import PAGE
            session=requests.Session();page=session.get(PAGE,timeout=20);page.raise_for_status()
            headers={'Content-Type':'application/json; charset=utf-8','Referer':PAGE}
            # Normal anonymous page fields remain only in memory; never log
            # cookies or CSRF values, and never read user credentials.
            for tag in re.findall(r'<meta\b[^>]+>',page.text):
                attrs=dict(re.findall(r'([\w_-]+)=["\x27]([^"\x27]*)["\x27]',tag))
                if attrs.get('name')=='_csrf':headers['X-CSRF-TOKEN']=attrs.get('content','')
            LOCAL.seoul=(session,headers)
        session,headers=LOCAL.seoul;response=session.post(url,json=request,headers=headers,timeout=30)
    path.write_bytes(response.content)
    save(receipt_path,dict(url=url,request=request,status=response.status_code,bytes=len(response.content),sha256=digest(path),retrieved_at=datetime.now(timezone.utc).isoformat()))
    response.raise_for_status();print('Collected',path.name,len(response.content),flush=True)


def collect():
    protocol=read(BUNDLE/'protocol.json')
    for name in ['ssod-product.html','ssod-product.receipt.json','ssod-index.html','ssod-index.receipt.json','ssod-pdf.pdf','ssod-pdf.receipt.json','ssod-inventory2026.tar.gz','ssod-inventory2026.receipt.json','seoul-candidates-2026.json','ssod-year2026list.html']:
        target=BUNDLE/'definitions'/name;target.parent.mkdir(exist_ok=True)
        if not target.exists():shutil.copyfile(DISCOVERY/name,target)
    jobs=[]
    for year in protocol['ssod']['years']:
        filename=f'SSOD_{STATION}_{year}.csv';url=f'https://www.ncei.noaa.gov/oa/synoptic-summary-of-the-day/v2/access/by-year/{year}/csv/{filename}'
        path=BUNDLE/'raw/ssod'/filename
        if year==2026 and not path.exists():
            source=DISCOVERY/'ssod-seoul2026.csv';receipt=read(DISCOVERY/'ssod-seoul2026.receipt.json')
            if digest(source)!=receipt['sha256'] or receipt['url']!=url:raise ValueError('Discovery source changed')
            path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,path);receipt['request']=None;save(path.with_suffix('.csv.receipt.json'),receipt)
        jobs.append((url,path,None))
    from scripts.research.collect_seoul_daily_holdout import request_month,ENDPOINT
    for pollutant in GASES:
        for month in protocol['gases']['months_2026']:
            request=request_month(month);request['pollutantType']=pollutant
            jobs.append((ENDPOINT,BUNDLE/'raw/seoul'/f'{pollutant}-2026-{month:02d}.json',request))
    # Independent public reads, at most two concurrent connections; source
    # receipts are retained and failed responses are never normalized.
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda job:fetch(job[0],job[1],request=job[2]),jobs))


def normalize():
    protocol=read(BUNDLE/'protocol.json');weather=[];sources={}
    for year in protocol['ssod']['years']:
        path=BUNDLE/'raw/ssod'/f'SSOD_{STATION}_{year}.csv';receipt=read(path.with_suffix('.csv.receipt.json'))
        if receipt['status']!=200 or digest(path)!=receipt['sha256']:raise ValueError('Unverified weather source')
        table=ssod_observations(pd.read_csv(path));table['source_file']=path.relative_to(BUNDLE).as_posix();weather.append(table);sources[path.relative_to(BUNDLE).as_posix()]=digest(path)
    observations=pd.concat(weather,ignore_index=True)
    if observations.date_utc.duplicated().any():raise ValueError('Overlapping weather years')
    observations.to_parquet(BUNDLE/'ssod_seoul_observed.parquet',index=False)
    days=pd.date_range('2018-01-01','2026-10-31');counts={}
    for delay in protocol['ssod']['publication_delay_scenarios_hours']:
        aligned=ssod_for_kst_days(observations,days,delay);aligned.to_parquet(BUNDLE/f'ssod_kst_context_delay{delay}h.parquet',index=False)
        counts[str(delay)]={field:int(aligned[field].notna().sum()) for field,*_ in MEANS.values()}
    mapping=read(GAS_SOURCE/'collection.json')['station_map'];gas=[]
    for pollutant in GASES:
        for month in protocol['gases']['months_2026']:
            path=BUNDLE/'raw/seoul'/f'{pollutant}-2026-{month:02d}.json';receipt=read(path.with_suffix('.json.receipt.json'))
            if receipt['status']!=200 or digest(path)!=receipt['sha256']:raise ValueError('Unverified gas source')
            frame=seoul_gas_observations(read(path),2026,month,mapping,pollutant);frame['source_file']=path.relative_to(BUNDLE).as_posix();gas.append(frame);sources[path.relative_to(BUNDLE).as_posix()]=digest(path)
    fresh=pd.concat(gas,ignore_index=True);fresh.to_parquet(BUNDLE/'seoul_gases_provisional_2026.parquet',index=False)
    from clicomap.data_access.replay_copollutants import MANIFEST,observation_days
    manifest=read(MANIFEST);old=ROOT/'clicomap/data'/manifest['inputs']['daily']['path']
    if digest(old)!=manifest['inputs']['daily']['sha256']:raise ValueError('Frozen historic gas source changed')
    historical=observation_days(pd.read_parquet(old));historical=historical.loc[historical.sgg_code.isin(mapping.values())]
    historical.to_parquet(BUNDLE/'seoul_gases_historic_2018_2025.parquet',index=False)
    sources[old.relative_to(ROOT).as_posix()]=digest(old)
    # This is an independent source comparison, not label replacement or fit.
    reference_path=ROOT/'clicomap/data/processed/model_improvement/intraday_fresh_lagged.parquet'
    reference=observation_days(pd.read_parquet(reference_path));comparison={}
    for pollutant,(field,unit,factor) in GASES.items():
        selected=fresh.loc[fresh.pollutant.eq(pollutant)&fresh.date.lt('2026-03-01')]
        paired=selected.merge(reference[['sgg_code','date',field]],on=['sgg_code','date'],validate='one_to_one')
        good=paired.value.notna()&paired[field].notna();difference=paired.loc[good,'value']-paired.loc[good,field]
        comparison[pollutant]=dict(n=int(good.sum()),unit=unit,mean_absolute_difference=float(difference.abs().mean()),max_absolute_difference=float(difference.abs().max()),p95_absolute_difference=float(difference.abs().quantile(.95)))
    summary=dict(version=protocol['version'],weather_rows=len(observations),weather_start=str(observations.date_utc.min().date()),weather_end=str(observations.date_utc.max().date()),
        weather_station_count=int(observations.STATION.nunique()),weather_locations=observations[['LATITUDE','LONGITUDE','ELEVATION']].drop_duplicates().to_dict('records'),weather_fields_qualified={field:int(observations[field].notna().sum()) for field,*_ in MEANS.values()},
        aligned_numeric_counts=counts,gas_rows=len(fresh),gas_numeric_counts={p:int(fresh.loc[fresh.pollutant.eq(p),'value'].notna().sum()) for p in GASES},
        reused_gas_rows=len(historical),overlap=comparison,source_hashes=sources,reference_gas_sha256=digest(reference_path),station_map_source_sha256=digest(GAS_SOURCE/'collection.json'),
        protocol_sha256=digest(BUNDLE/'protocol.json'),producer_sha256=digest(Path(__file__)),parser_sha256=digest(ROOT/'clicomap/research_validation/forecast_covariates.py'),
        no_model_promotion=True,policy_causality_validated=False,publication_times_verified=False)
    summary['files']={p.name:digest(p) for p in BUNDLE.glob('*.parquet')}
    summary['definitions']={p.name:digest(p) for p in (BUNDLE/'definitions').iterdir() if p.is_file()}
    save(BUNDLE/'collection.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('source_hashes','files')},indent=2),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=['register','collect','normalize']);args=parser.parse_args();{'register':register,'collect':collect,'normalize':normalize}[args.stage]()
