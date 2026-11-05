"""Independent date-index audit of every prepared model input value."""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .forecast_covariates import GASES,MEANS,verify_collection


def verify_prepared(directory,repository):
    directory=Path(directory);repository=Path(repository)
    read=lambda p:json.loads(Path(p).read_text(encoding='utf-8'))
    digest=lambda p:sha256(Path(p).read_bytes()).hexdigest()
    prep=read(directory/'preparation.json');protocol=read(directory/'protocol.json')
    if digest(directory/'protocol.json')!=prep['protocol_sha256']:raise ValueError('Input protocol changed')
    for name,expected in prep['files'].items():
        if digest(directory/name)!=expected:raise ValueError('Prepared input hash differs')
    for name,expected in prep['sources'].items():
        if digest(repository/name)!=expected:raise ValueError('Prepared source hash differs')
    source=repository/'data/forecast_covariates/2026-11-04';source_verification=verify_collection(source)
    weather=pd.read_parquet(source/'ssod_seoul_observed.parquet').set_index('date_utc')
    historical=pd.read_parquet(source/'seoul_gases_historic_2018_2025.parquet')
    recent=pd.read_parquet(source/'seoul_gases_provisional_2026.parquet').pivot(index=['sgg_code','date'],columns='field',values='value').reset_index()
    gases=pd.concat([historical,recent],ignore_index=True).set_index(['sgg_code','date']).sort_index()
    cache=repository/'tmp/planning/quantile61/panel.parquet';cache_receipt=read(cache.parent/'panel-receipt.json')
    if digest(cache)!=cache_receipt['cache_sha256']:raise ValueError('PM source cache changed')
    pm=pd.read_parquet(cache,columns=['sgg_code','date','pm25'])
    pm_directory=repository/'data/seoul_daily_holdout/2026-11-04';pm_collection=read(pm_directory/'collection.json')
    new_pm=pd.read_parquet(pm_directory/pm_collection['normalized_file'],columns=['sgg_code','date','pm25'])
    pm['date']=pd.to_datetime(pm.date);new_pm['date']=pd.to_datetime(new_pm.date)
    pm=pd.concat([pm,new_pm.loc[new_pm.date.ge('2026-05-01')]],ignore_index=True).set_index(['sgg_code','date']).sort_index()
    gas_fields=[field for field,_,_ in GASES.values()];met_fields=[field for field,*_ in MEANS.values()];counts={}
    for split in ('calibration','query'):
        keys=pd.read_parquet(directory/split/'keys.parquet');context=np.load(directory/split/'pm.npy',mmap_mode='r')
        arrays={name:np.load(directory/split/(name+'_cov.npy'),mmap_mode='r') for name,spec in protocol['variants'].items() if spec['fields']}
        for region,part in keys.groupby('region'):
            dates=part.date.to_numpy(dtype='datetime64[D]')[:,None]-np.arange(protocol['context_days'],0,-1).astype('timedelta64[D]')[None,:]
            if not (dates<part.date.to_numpy(dtype='datetime64[D]')[:,None]).all():raise ValueError('Target date entered source window')
            expected=pm.loc[region,'pm25'].reindex(pd.DatetimeIndex(dates.ravel())).to_numpy().reshape(len(part),96).astype(np.float32)
            try:np.testing.assert_array_equal(context[part.index],expected)
            except AssertionError as exc:raise ValueError('PM input source-day audit differs') from exc
            for name,spec in protocol['variants'].items():
                if not spec['fields']:continue
                delay_days=spec['delay_hours']//24
                gas_dates=dates-np.timedelta64(delay_days,'D')
                # For integer-day delay scenarios, UTC source day = KST input
                # label -1 day -delay. This independently checks the helper's
                # timezone conversion, with source UTC end before cutoff.
                met_dates=dates-np.timedelta64(1+delay_days,'D')
                gas=gases.loc[region,gas_fields].reindex(pd.DatetimeIndex(gas_dates.ravel())).to_numpy().reshape(len(part),96,3)
                met=weather[met_fields].reindex(pd.DatetimeIndex(met_dates.ravel())).to_numpy().reshape(len(part),96,4)
                channels=pd.Index(gas_fields+met_fields).get_indexer(spec['fields'])
                expected=np.concatenate([gas,met],axis=-1)[:,:,channels].transpose(0,2,1).astype(np.float32)
                try:np.testing.assert_array_equal(arrays[name][part.index],expected)
                except AssertionError as exc:raise ValueError('Covariate source-day input audit differs') from exc
        counts[split]=dict(rows=len(keys),pm_values=int(context.size),covariate_values=sum(int(array.size) for array in arrays.values()),
            first_target=str(keys.date.min().date()),last_target=str(keys.date.max().date()),
            last_gas_day_lag_from_target={'0h':1,'48h':3},last_weather_source_day_lag_from_target={'0h':2,'48h':4})
    return dict(protocol_sha256=digest(directory/'protocol.json'),preparation_sha256=digest(directory/'preparation.json'),
        source_collection_sha256=digest(source/'collection.json'),source_verification=source_verification,splits=counts,
        all_prepared_values_replayed=True,target_and_future_excluded=True,publication_times_verified=False,
        independent_rule='Direct source-date reindex, not observed_inputs/past_covariate_windows or SSOD KST alignment helper',
        producer_sha256=digest(Path(__file__)))
