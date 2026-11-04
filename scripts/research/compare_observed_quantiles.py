"""Fixed nonlinear past-observation quantiles, paired with archived PM-only models."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.pm_autoregressive import features as pm_features,padding,summarize,date_block_comparison
from clicomap.research_validation.observed_quantile_features import features as cov_features
from clicomap.research_validation.timestral_covariate_inputs import VARIANTS,GAS_FIELDS
from scripts.research.compare_pm_autoregressive import panel

WORK=ROOT/'tmp/planning/observed_quantile71';BUNDLE=ROOT/'data/observed_quantile/2026-11-04'
SOURCE=ROOT/'data/forecast_covariates/2026-11-04';REFERENCE=ROOT/'data/pm_autoregressive/2026-11-04'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def verify(path,expected):
    if digest(path)!=expected:raise ValueError('Changed source: '+str(path))


def register():
    import sklearn
    WORK.mkdir(parents=True,exist_ok=True)
    if (WORK/'protocol.json').exists():raise FileExistsError('Preserve registered protocol')
    base=read(REFERENCE/'protocol.json')
    save(WORK/'protocol.json',dict(version='observed_quantile_ablation_v1',registered_at=pd.Timestamp.now(tz='UTC').isoformat(),
        train_end='2024-06-30',calibration=base['calibration'],periods=base['periods'],variants=VARIANTS,tree=base['tree'],
        quantiles=[.05,.5,.95],sklearn=sklearn.__version__,threads=4,
        features='Original PM lag/calendar/region features plus, for each registered gas/weather channel, latest, previous,3/7day past mean and latest-previous; no future data',
        training='Same all-eligible train period; native quantile loss without high-day weights; no post-holdout tuning or model selection',
        missingness='No new covariate completeness filter; native missing-value branches; gaps remain calendar days',
        release_delay='Use same SSOD UTC/KST0/48h alignment and gas0/48h assumption as Timestral ablation; PM timing still unverified',
        calibration_rule='Per-region nonnegative CQR, H22024 only; compare repaired raw quantile intervals and separately CQR',
        uncertainty='7day date blocks, all districts on a date jointly resampled; 1000 repeats seed71',
        no_model_promotion=True,outer_periods_previously_inspected=True,retrospective_diagnostic=True,
        baseline='Previously frozen PM-only AR quantile outputs and identical region/target identities',
        limits=['One shared reference weather station; provisional2026 gas/PM means',
            'Learned observational prediction is not regional chemistry or a causal policy response',
            'No verified release timestamps or exchangeable conformal-coverage guarantee',
            'Previously inspected2025/2026 periods; sparse summer high-event dates'],
        reference_protocol_sha256=digest(REFERENCE/'protocol.json')))
    print('Registered fixed nonlinear covariate study',flush=True)


def fit():
    from sklearn.ensemble import HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits
    import sklearn,joblib
    from clicomap.research_validation.forecast_covariates import verify_collection
    protocol=read(WORK/'protocol.json')
    if (WORK/'fit.json').exists():raise FileExistsError('Preserve fitted candidates')
    if sklearn.__version__!=protocol['sklearn']:raise ValueError('Library version differs')
    verify_collection(SOURCE);reference_study=read(REFERENCE/'study.json')
    for name,expected in reference_study['files'].items():verify(REFERENCE/name,expected)
    old=pd.read_parquet(REFERENCE/'paired_forecasts.parquet');baseline=old.loc[old.model.eq('ar_quantile')].copy()
    keys=baseline[['region','date','period','observed','training_p80']].copy();oldcal=pd.read_parquet(REFERENCE/'calibration_forecasts.parquet')
    raw,sources,dependencies=panel();regions=sorted(keys.region.unique());base_frames=[]
    for region,part in raw.groupby('sgg_code',sort=True):
        y=part.set_index('date').pm25.reindex(pd.date_range(part.date.min(),'2026-10-31'))
        x=pm_features(y);x['region']=region;x['region_index']=float(regions.index(region));x['observed']=y;base_frames.append(x.rename_axis('date').reset_index())
    data=pd.concat(base_frames,ignore_index=True);eligible=data.observed.notna()&data.lag_1.notna();train=eligible&data.date.le(protocol['train_end']);cal=eligible&data.date.between(*protocol['calibration'])
    base_columns=[c for c in data if c not in ('region','date','observed')]
    fresh=pd.read_parquet(SOURCE/'seoul_gases_provisional_2026.parquet').pivot(index=['sgg_code','date'],columns='field',values='value').reset_index()
    gas=pd.concat([pd.read_parquet(SOURCE/'seoul_gases_historic_2018_2025.parquet'),fresh],ignore_index=True).set_index(['sgg_code','date']).sort_index()
    weather={delay:pd.read_parquet(SOURCE/f'ssod_kst_context_delay{delay}h.parquet').set_index('input_date_kst') for delay in (0,48)}
    rows=[];calrows=[];fitted={};timing={};files={}
    # The archived control carries the same raw q50 and repaired q05/q95.
    rows.append(baseline.assign(variant='pm_only',q05=baseline.lower,q50=baseline.predicted,q95=baseline.upper)[['region','date','period','observed','training_p80','variant','q05','q50','q95']])
    calrows.append(oldcal.assign(variant='pm_only')[['region','date','observed','variant','q05','q50','q95']])
    for variant,spec in protocol['variants'].items():
        if variant=='pm_only':continue
        frame=data.copy();cov=[]
        for region,part in data.groupby('region',sort=True):
            days=pd.DatetimeIndex(part.date);g=gas.loc[region,GAS_FIELDS].reindex(days);w=weather[spec['delay_hours']].reindex(days)
            c=cov_features(g,w,variant);c.index=part.index;cov.append(c)
        extra=pd.concat(cov).sort_index();frame=pd.concat([frame,extra],axis=1);columns=base_columns+list(extra.columns);x=frame[columns];values={};models={};start=time.perf_counter()
        with threadpool_limits(limits=protocol['threads']):
            for name,quantile in zip(('q05','q50','q95'),protocol['quantiles']):
                model=HistGradientBoostingRegressor(**protocol['tree'],loss='quantile',quantile=quantile,categorical_features=[columns.index('region_index')])
                model.fit(x.loc[train],frame.loc[train,'observed']);values[name]=np.maximum(0,model.predict(x));models[name]=model
        timing[variant]=dict(fit_and_full_prediction_seconds=time.perf_counter()-start,feature_columns=columns)
        fitted[variant]=models
        for name,value in values.items():frame[name]=value
        calrows.append(frame.loc[cal,['region','date','observed','q05','q50','q95']].assign(variant=variant))
        query=keys.rename(columns={'observed':'reference_observed'}).merge(frame,on=['region','date'],how='left',validate='one_to_one')
        np.testing.assert_allclose(query.observed,query.reference_observed,rtol=1e-9,atol=1e-9)
        rows.append(query.assign(observed=query.reference_observed,variant=variant)[['region','date','period','observed','training_p80','variant','q05','q50','q95']])
        query[columns].to_parquet(WORK/(variant+'_query_features.parquet'),index=False)
        files[variant+'_query_features.parquet']=digest(WORK/(variant+'_query_features.parquet'))
        print(variant,'trained',int(train.sum()),'cal',int(cal.sum()),'seconds',round(timing[variant]['fit_and_full_prediction_seconds'],2),flush=True)
    pd.concat(rows,ignore_index=True).to_parquet(WORK/'raw_query.parquet',index=False);pd.concat(calrows,ignore_index=True).to_parquet(WORK/'raw_calibration.parquet',index=False)
    joblib.dump(fitted,WORK/'models.joblib')
    for name in ('raw_query.parquet','raw_calibration.parquet','models.joblib'):files[name]=digest(WORK/name)
    save(WORK/'fit.json',dict(protocol_sha256=digest(WORK/'protocol.json'),sources={**sources,**{p.relative_to(ROOT).as_posix():digest(p) for p in [SOURCE/'collection.json',REFERENCE/'study.json',REFERENCE/'paired_forecasts.parquet',REFERENCE/'calibration_forecasts.parquet']}},
        dependencies=dependencies,files=files,timing=timing,train_rows=int(train.sum()),calibration_rows=int(cal.sum()),no_outer_score_selection=True,
        producer_sha256=digest(Path(__file__)),feature_producer_sha256=digest(ROOT/'clicomap/research_validation/observed_quantile_features.py')))
    print('Fixed candidates preserved; no outer metrics inspected yet',flush=True)


def score():
    protocol=read(WORK/'protocol.json');fit=read(WORK/'fit.json');verify(WORK/'protocol.json',fit['protocol_sha256'])
    for name,expected in fit['files'].items():verify(WORK/name,expected)
    raw=pd.read_parquet(WORK/'raw_query.parquet');cal=pd.read_parquet(WORK/'raw_calibration.parquet');rows=[];correction=[]
    for variant in protocol['variants']:
        c=cal.loc[cal.variant.eq(variant)];q=raw.loc[raw.variant.eq(variant)];pads={}
        for region,part in c.groupby('region'):
            low=part[['q05','q50','q95']].min(axis=1);high=part[['q05','q50','q95']].max(axis=1);amount=padding(part.observed,low,high);pads[region]=amount
            correction.append(dict(variant=variant,region=region,n=len(part),padding=amount))
        low=q[['q05','q50','q95']].min(axis=1).to_numpy();high=q[['q05','q50','q95']].max(axis=1).to_numpy()
        for calibrated in (False,True):
            pad=q.region.map(pads).to_numpy() if calibrated else 0
            rows.append(q[['region','date','period','observed','training_p80']].assign(model=variant+('_cqr' if calibrated else ''),predicted=q.q50,lower=np.maximum(0,low-pad),upper=high+pad))
    ledger=pd.concat(rows,ignore_index=True);regional,summary=summarize(ledger);bootstrap={}
    for period,part in ledger.groupby('period'):
        bootstrap[period]={variant:date_block_comparison(part,variant,'pm_only',seed=71) for variant in protocol['variants'] if variant!='pm_only'}
    BUNDLE.mkdir(parents=True,exist_ok=True)
    for name in ('protocol.json','fit.json','raw_query.parquet','raw_calibration.parquet'):(BUNDLE/name).write_bytes((WORK/name).read_bytes())
    ledger.to_parquet(BUNDLE/'paired_forecasts.parquet',index=False);pd.DataFrame(correction).to_csv(BUNDLE/'calibration.csv',index=False,lineterminator='\n');regional.to_csv(BUNDLE/'regional_metrics.csv',index=False,lineterminator='\n')
    save(BUNDLE/'bootstrap.json',bootstrap)
    save(BUNDLE/'study.json',dict(version=protocol['version'],metrics=summary,no_model_promotion=True,retrospective_diagnostic=True,publication_times_verified=False,
        producer_sha256=digest(Path(__file__)),feature_producer_sha256=digest(ROOT/'clicomap/research_validation/observed_quantile_features.py'),files={p.name:digest(p) for p in BUNDLE.iterdir() if p.name!='study.json'}))
    print(json.dumps(summary,indent=2),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('stage',choices=['register','fit','score']);args=parser.parse_args();{'register':register,'fit':fit,'score':score}[args.stage]()
