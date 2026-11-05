"""Fixed cheap PM-only models; retrospective comparison, never auto-promotion."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.research_validation.pm_autoregressive import features,padding,summarize,date_block_comparison
from clicomap.research_validation.policy_reliability import Ridge

WORK=ROOT/'tmp/planning/autoreg66'
BUNDLE=ROOT/'data/pm_autoregressive/2026-11-04'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def verify(path,expected):
    if digest(path)!=expected:raise ValueError('Source changed: '+str(path))


def register():
    import sklearn
    WORK.mkdir(parents=True,exist_ok=True)
    path=WORK/'protocol.json'
    if path.exists():raise FileExistsError('Do not overwrite a registered model comparison')
    save(path,dict(version='pm_autoregressive_diagnostic_v1',registered_at=pd.Timestamp.now(tz='UTC').isoformat(),
        train_end='2024-06-30',calibration=['2024-07-01','2024-12-31'],
        periods={'2025':['2025-01-01','2025-12-31'],'2026_Jan_Apr':['2026-01-01','2026-04-30'],'2026_May_Oct':['2026-05-01','2026-10-31']},
        geography='Same25 Seoul districts; no national-generalization claim',
        features='PM lags1,2,3,7,14,28; past means3,7,14,28; std7,28; EWMA span7; lag1-lag7; missing lag count; annual/weekday sin/cos; region categorical for trees',
        ridge_alpha=10.,tree=dict(max_iter=100,max_leaf_nodes=15,min_samples_leaf=80,l2_regularization=1.,early_stopping=False,random_state=66),
        quantiles=[.05,.5,.95],interval_repair='lower=min(q05,q50,q95), upper=max(q05,q50,q95); center=nonnegative q50',
        calibration_rule='Per-region nonnegative CQR padding, rank ceil((n+1)*0.9), at least60 days; same method around ridge point',
        variants=['ar_ridge','ar_quantile','ar_quantile_cqr'],threads=4,sklearn=sklearn.__version__,
        no_model_promotion=True,previous_results_inspected=True,
        comparisons='Retrospective diagnostic after prior2025/2026 results were seen; NOT a new blind validation',
        cost=dict(queries=24,repeats=3,warmups=3,selection='Evenly spaced input order; no error-based selection',scope='Prepared fitted model and features; three quantile predictions together; exclude loading, feature construction, LLM, data access, UI'),
        bootstrap=dict(block_days=7,repeats=1000,seed=66),
        sources=['https://arxiv.org/abs/1905.03222','https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html'],
        limitations=['2026May-Oct provisional integer PM, no hourly-completeness assurance',
            'Chronological split lacks exchangeability or high-event coverage guarantee',
            'No weather inputs; comparisons onMay-Oct do not evaluate the weather-selected baseline',
            'Publication-time and foundation-model pretraining contamination unverified',
            'Forecast ranges are not causal policy concentration/health ranges']))
    print('Registered protocol:',path,flush=True)


def panel():
    cache=ROOT/'tmp/planning/quantile61/panel.parquet';receipt=read(cache.parent/'panel-receipt.json')
    verify(cache,receipt['cache_sha256'])
    for name,expected in receipt['sources'].items():verify(ROOT/name,expected)
    source=ROOT/'data/seoul_daily_holdout/2026-11-04';collection=read(source/'collection.json')
    fresh_path=source/collection['normalized_file'];verify(fresh_path,collection['normalized_sha256'])
    past=pd.read_parquet(cache,columns=['sgg_code','date','pm25'])
    fresh=pd.read_parquet(fresh_path,columns=['sgg_code','date','pm25'])
    past['date']=pd.to_datetime(past.date);fresh['date']=pd.to_datetime(fresh.date)
    regions=sorted(fresh.sgg_code.unique());past=past.loc[past.sgg_code.isin(regions)]
    fresh=fresh.loc[fresh.date.ge('2026-05-01')]
    table=pd.concat([past,fresh],ignore_index=True).sort_values(['sgg_code','date'])
    if len(regions)!=25 or table.duplicated(['sgg_code','date']).any():raise ValueError('Expected25 nonoverlapping Seoul histories')
    sources={cache.relative_to(ROOT).as_posix():digest(cache),fresh_path.relative_to(ROOT).as_posix():digest(fresh_path)}
    return table,sources,receipt['sources']


def references():
    paths=[ROOT/'data/timestral_hindcast/2026-11-03/paired_forecasts_2025.parquet',ROOT/'data/timestral_hybrid/2026-11-03/forecast_days.parquet',ROOT/'data/pm_only_seasons/2026-11-04/paired_forecasts.parquet']
    old=pd.read_parquet(paths[0]);winter=pd.read_parquet(paths[1]);summer=pd.read_parquet(paths[2]);rows=[]
    old=old.loc[old.region.isin(summer.region.unique())]
    winter=winter.loc[winter.region.isin(summer.region.unique()) & winter.observed.notna()]
    identity=['region','date','observed','training_p80']
    for period,frame,values in [('2025',old,{
        'selected_weather':('selected_pretest','selected_pretest_lower','selected_pretest_upper'),
        'timestral_28m':('timestral','timestral_lower','timestral_upper')}),('2026_Jan_Apr',winter,{
        'selected_weather':('center','baseline_lower','baseline_upper'),
        'timestral_28m':('q50','q05','q95'),
        'weather_timestral_28m':('center','hybrid_lower','hybrid_upper')})]:
        for model,(point,lo,hi) in values.items():
            rows.append(frame[identity].assign(period=period,model=model,predicted=frame[point],lower=frame[lo],upper=frame[hi]))
    rows.append(summer.assign(period='2026_May_Oct'))
    return pd.concat(rows,ignore_index=True),{p.relative_to(ROOT).as_posix():digest(p) for p in paths}


def fit():
    import sklearn
    from sklearn.ensemble import HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits
    import joblib
    protocol=read(WORK/'protocol.json')
    if sklearn.__version__!=protocol['sklearn']:raise ValueError('Library version changed')
    if (WORK/'fit.json').exists():raise FileExistsError('Preserve existing fit; do not refit after inspecting results')
    started=time.perf_counter();raw,sources,dependencies=panel();frames=[]
    for region,local in raw.groupby('sgg_code',sort=True):
        y=local.set_index('date').pm25.reindex(pd.date_range(local.date.min(),'2026-10-31'))
        x=features(y);x['region']=region;x['region_index']=float(sorted(raw.sgg_code.unique()).index(region));x['observed']=y
        frames.append(x.rename_axis('date').reset_index())
    data=pd.concat(frames,ignore_index=True);eligible=data.observed.notna() & data.lag_1.notna()
    train=eligible & data.date.le(protocol['train_end']);cal=eligible & data.date.between(*protocol['calibration'])
    columns=[c for c in data if c not in ('region','date','observed')];ridge_columns=[c for c in columns if c!='region_index']
    timing=dict(feature_seconds=time.perf_counter()-started,train_rows=int(train.sum()),calibration_rows=int(cal.sum()),feature_columns=columns)
    x=data[columns];models={};predictions={};start=time.perf_counter();ridge=np.zeros(len(data))
    with threadpool_limits(limits=protocol['threads']):
        for region,local in data.groupby('region'):
            ids=local.index;take=train.loc[ids]
            model=Ridge.fit(x.loc[ids[take],ridge_columns],local.loc[take,'observed'],protocol['ridge_alpha'])
            models['ridge_'+region]=model;ridge[ids]=np.maximum(0,model.predict(x.loc[ids,ridge_columns]))
        timing['ridge_fit_and_all_prediction_seconds']=time.perf_counter()-start;predictions['ridge']=ridge
        for name,quantile in zip(('q05','q50','q95'),protocol['quantiles']):
            model=HistGradientBoostingRegressor(**protocol['tree'],loss='quantile',quantile=quantile,categorical_features=[columns.index('region_index')])
            start=time.perf_counter();model.fit(x.loc[train],data.loc[train,'observed']);trained=time.perf_counter()
            predictions[name]=np.maximum(0,model.predict(x));models[name]=model
            timing[name]=dict(fit_seconds=trained-start,all_rows_predict_seconds=time.perf_counter()-trained)
            print(name,timing[name],flush=True)
    for name,values in predictions.items():data[name]=values
    calibration=data.loc[cal,['region','date','observed','ridge','q05','q50','q95']]
    calibration.to_parquet(WORK/'calibration_forecasts.parquet',index=False)
    reference,ref_sources=references();keys=reference[['region','date','observed','training_p80','period']].drop_duplicates()
    if keys.duplicated(['region','date']).any():raise ValueError('Reference labels differ between models')
    query=keys.rename(columns={'observed':'reference_observed'}).merge(data,on=['region','date'],validate='one_to_one',how='left')
    if query.lag_1.isna().any():raise ValueError('Unpaired prior day')
    np.testing.assert_allclose(query.observed,query.reference_observed,rtol=1e-9,atol=1e-9)
    query['observed']=query.reference_observed;query.drop(columns=['reference_observed']).to_parquet(WORK/'query_features.parquet',index=False)
    reference.to_parquet(WORK/'reference_forecasts.parquet',index=False)
    joblib.dump(models,WORK/'models.joblib')
    save(WORK/'fit.json',dict(protocol_sha256=digest(WORK/'protocol.json'),sources={**sources,**ref_sources},dependencies=dependencies,
        timing=timing,train_period=[str(data.loc[train,'date'].min().date()),str(data.loc[train,'date'].max().date())],
        calibration_period=[str(data.loc[cal,'date'].min().date()),str(data.loc[cal,'date'].max().date())],
        producer_sha256=digest(Path(__file__)),feature_producer_sha256=digest(ROOT/'clicomap/research_validation/pm_autoregressive.py'),
        files={name:digest(WORK/name) for name in ['models.joblib','calibration_forecasts.parquet','query_features.parquet','reference_forecasts.parquet']}))
    print('Saved fixed fit and predictions without inspecting evaluation scores',flush=True)


def score():
    protocol=read(WORK/'protocol.json');run=read(WORK/'fit.json')
    verify(WORK/'protocol.json',run['protocol_sha256'])
    for name,expected in run['files'].items():verify(WORK/name,expected)
    query=pd.read_parquet(WORK/'query_features.parquet');cal=pd.read_parquet(WORK/'calibration_forecasts.parquet')
    correction=[]
    for region,part in cal.groupby('region'):
        lo=part[['q05','q50','q95']].min(axis=1);hi=part[['q05','q50','q95']].max(axis=1)
        correction.append(dict(region=region,n=len(part),ridge_radius=padding(part.observed,part.ridge,part.ridge),quantile_padding=padding(part.observed,lo,hi)))
    correction=pd.DataFrame(correction);lookup=correction.set_index('region')
    point=query.q50.to_numpy();lo=query[['q05','q50','q95']].min(axis=1).to_numpy();hi=query[['q05','q50','q95']].max(axis=1).to_numpy()
    radius=query.region.map(lookup.ridge_radius).to_numpy();pad=query.region.map(lookup.quantile_padding).to_numpy()
    rows=[pd.read_parquet(WORK/'reference_forecasts.parquet')]
    for name,(center,lower,upper) in dict(ar_ridge=(query.ridge,np.maximum(0,query.ridge-radius),query.ridge+radius),
        ar_quantile=(point,lo,hi),ar_quantile_cqr=(point,np.maximum(0,lo-pad),hi+pad)).items():
        rows.append(query[['region','date','period','observed','training_p80']].assign(model=name,predicted=np.asarray(center),lower=np.asarray(lower),upper=np.asarray(upper)))
    ledger=pd.concat(rows,ignore_index=True);regional,metrics=summarize(ledger)
    bootstrap={}
    for period,part in ledger.groupby('period'):
        bootstrap[period]={name:date_block_comparison(part,name,'timestral_28m',repeats=protocol['bootstrap']['repeats'],block=protocol['bootstrap']['block_days'],seed=protocol['bootstrap']['seed']) for name in protocol['variants']}
    BUNDLE.mkdir(parents=True,exist_ok=True)
    ledger.to_parquet(BUNDLE/'paired_forecasts.parquet',index=False);regional.to_csv(BUNDLE/'regional_metrics.csv',index=False,lineterminator='\n')
    correction.to_csv(BUNDLE/'calibration.csv',index=False,lineterminator='\n')
    for name in ['protocol.json','fit.json','calibration_forecasts.parquet']:(BUNDLE/name).write_bytes((WORK/name).read_bytes())
    save(BUNDLE/'bootstrap.json',bootstrap)
    save(BUNDLE/'study.json',dict(version=protocol['version'],metrics=metrics,no_model_promotion=True,retrospective_diagnostic=True,
        source_final_confirmed={'2025':True,'2026_Jan_Apr':False,'2026_May_Oct':False},
        aggregation='Pooled paired region/day metrics; macroMAE and macro interval score also supplied; same-date regions resampled jointly',
        files={name:digest(BUNDLE/name) for name in ['paired_forecasts.parquet','regional_metrics.csv','calibration.csv','protocol.json','fit.json','calibration_forecasts.parquet','bootstrap.json']},
        producer_sha256=digest(Path(__file__)),feature_producer_sha256=digest(ROOT/'clicomap/research_validation/pm_autoregressive.py')))
    print(json.dumps(metrics,indent=2),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=['register','fit','score']);args=parser.parse_args()
    {'register':register,'fit':fit,'score':score}[args.stage]()
