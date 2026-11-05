"""Frozen quantile-boosting and split calibration, evaluated on two later periods."""
import json
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from scripts.research.validate_timestral_hybrid import input_panel,combine
from scripts.research.compare_timestral_pm25 import interval_score,digest
from clicomap.research_validation.normal_context import features,WEATHER
from clicomap.research_validation.policy_reliability import interval_radius

WORK=ROOT/'tmp/planning/quantile61'


def cached_panel():
    receipt=WORK/'panel-receipt.json';cache=WORK/'panel.parquet'
    if receipt.exists() and cache.exists():
        saved=json.loads(receipt.read_text(encoding='utf-8'))
        if digest(cache)!=saved['cache_sha256']:raise ValueError('Prepared panel changed')
        for path,expected in saved['sources'].items():
            if digest(ROOT/path)!=expected:raise ValueError('Panel source changed: '+path)
        return pd.read_parquet(cache),saved['sources']
    panel,sources,_=input_panel()
    sources.update({p:digest(ROOT/p) for p in ['scripts/research/validate_timestral_hybrid.py',
        'clicomap/pipeline/common.py','clicomap/pipeline/observations.py','clicomap/research_validation/policy_reliability.py']})
    panel.to_parquet(cache,index=False)
    receipt.write_text(json.dumps(dict(cache_sha256=digest(cache),sources=sources),indent=2),encoding='utf-8')
    return panel,sources


def padding(observed,lower,upper,alpha=.1):
    """Nonnegative split-conformal padding; no time-series coverage guarantee."""
    if not 0<alpha<1:raise ValueError('Invalid alpha')
    scores=np.maximum.reduce([lower-observed,observed-upper,np.zeros(len(observed))])
    if not len(scores) or not np.isfinite(scores).all():raise ValueError('Invalid calibration scores')
    rank=min(len(scores),int(np.ceil((len(scores)+1)*(1-alpha))))
    return float(np.sort(scores)[rank-1])


def summarize(frame):
    rows=[]
    for (period,model,region),part in frame.groupby(['period','model','region']):
        high=part.observed.gt(part.training_p80)
        hit=part.observed.between(part.lower,part.upper)
        error=part.predicted-part.observed
        alert=part.upper.gt(part.training_p80)
        rows.append(dict(period=period,model=model,region=region,n=len(part),high_n=int(high.sum()),
            mae=error.abs().mean(),high_bias=error[high].mean(),coverage=hit.mean(),high_coverage=hit[high].mean(),
            width=(part.upper-part.lower).mean(),interval_score=interval_score(part.observed,part.lower,part.upper).mean(),
            alert_share=alert.mean(),alert_recall=(alert & high).sum()/high.sum() if high.any() else np.nan,
            alert_precision=(alert & high).sum()/alert.sum() if alert.any() else np.nan))
    regional=pd.DataFrame(rows)
    summary={}
    for (period,model),part in regional.groupby(['period','model']):
        summary.setdefault(period,{})[model]=dict(n=int(part.n.sum()),high_n=int(part.high_n.sum()),regions=len(part),
            mae=part.mae.mean(),high_bias=part.high_bias.median(),coverage=part.coverage.median(),
            high_coverage=part.high_coverage.median(),width=part.width.mean(),interval_score=part.interval_score.mean(),
            alert_share=part.alert_share.mean(),alert_recall=part.alert_recall.median(),alert_precision=part.alert_precision.median())
    return regional,summary


def main():
    WORK.mkdir(parents=True,exist_ok=True)
    protocol=dict(train_end='2024-06-30',calibration_start='2024-07-01',calibration_end='2024-12-31',
        periods={'2025':['2025-01-01','2025-12-31'],'2026_Jan_Apr':['2026-01-01','2026-04-30']},
        tree=dict(max_iter=100,max_leaf_nodes=15,min_samples_leaf=80,l2_regularization=1.,early_stopping=False,random_state=59),
        quantiles=[.05,.95],alpha=.1,threads=4,sklearn=sklearn.__version__,
        correction='per-region nonnegative split-conformal padding; finite-sample order statistic; chronological calibration, no exchangeability guarantee',
        interval_repair='sort lower/upper and include separately trained point before calibration',
        gate='Both periods: MAE noninferior, high-day coverage >= existing Timestral hybrid, interval score <= hybrid. Research only, no automatic promotion.',
        note='All settings fixed before this fit. Both periods already inspected for earlier candidate research; not a fresh independent model-selection holdout.')
    (WORK/'protocol.json').write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    panel,sources=cached_panel()
    started=time.perf_counter()
    frames=[]
    for region,part in panel.groupby('sgg_code',sort=True):
        target,x=features(part[['date','pm25']],part[['date',*WEATHER]])
        x['region_index']=int(region)
        x['pm_lag3']=target.pm25.shift(3)
        x['pm_ewma']=target.pm25.shift(1).ewm(alpha=.3,min_periods=1).mean()
        x['observed']=target.pm25;x['region']=region
        frames.append(x.rename_axis('date').reset_index())
    data=pd.concat(frames,ignore_index=True).sort_values(['region','date']).reset_index(drop=True)
    columns=[c for c in data if c not in ['date','region','observed']]
    x=data[columns].copy();x.region_index=pd.Categorical(x.region_index).codes.astype(float)
    eligible=data.observed.notna() & data.pm_lag_1.notna()
    train=eligible & data.date.le(protocol['train_end'])
    cal=eligible & data.date.between(protocol['calibration_start'],protocol['calibration_end'])
    test=eligible & data.date.between('2025-01-01','2026-04-30')
    timing={'features_seconds':time.perf_counter()-started,'train_rows':int(train.sum()),'predict_rows':len(data)}
    prediction={}
    with threadpool_limits(limits=4):
        for name,loss,quantile in [('point','squared_error',None),('q05','quantile',.05),('q95','quantile',.95)]:
            model=HistGradientBoostingRegressor(**protocol['tree'],loss=loss,quantile=quantile,
                categorical_features=[columns.index('region_index')])
            start=time.perf_counter();model.fit(x.loc[train],data.loc[train,'observed']);fit=time.perf_counter()
            prediction[name]=np.maximum(0.,model.predict(x))
            timing[name]=dict(fit_seconds=fit-start,predict_seconds=time.perf_counter()-fit)
            batch=x.loc[data.date.eq('2026-04-30')]
            if len(batch)!=250:raise ValueError('Expected one-day 250-region timing batch')
            model.predict(batch)
            runs=[]
            for repeat in range(30):
                tick=time.perf_counter();model.predict(batch);runs.append(time.perf_counter()-tick)
            timing[name].update(batch_rows=len(batch),warm_runs=30,batch_median_seconds=float(np.median(runs)),batch_p95_seconds=float(np.quantile(runs,.95)))
            print(name,timing[name],flush=True)
    low=np.minimum.reduce([prediction['q05'],prediction['q95'],prediction['point']])
    high=np.maximum.reduce([prediction['q05'],prediction['q95'],prediction['point']])
    radii={};pads={}
    for region,part in data.loc[cal].groupby('region'):
        if len(part)<90:raise ValueError('Insufficient calibration '+region)
        ids=part.index
        radii[region]=interval_radius(part.observed-prediction['point'][ids])
        pads[region]=padding(part.observed.to_numpy(),low[ids],high[ids])
    query=data.loc[test,['date','region','observed']].copy().assign(feature_index=lambda d:d.index).reset_index(drop=True)
    previous=pd.read_parquet(ROOT/'data/timestral_hindcast/2026-11-03/paired_forecasts_2025.parquet')
    prior=previous[['date','region','observed','training_p80','selected_pretest','selected_pretest_lower','selected_pretest_upper']].rename(
        columns=dict(selected_pretest='center',selected_pretest_lower='baseline_lower',selected_pretest_upper='baseline_upper'))
    prior['hybrid_lower'],prior['hybrid_upper']=combine(prior.center,previous[['timestral_lower','timestral','timestral_upper']].to_numpy())
    recent=pd.read_parquet(ROOT/'data/timestral_hybrid/2026-11-03/forecast_days.parquet')
    reference=pd.concat([prior,recent.loc[recent.observed.notna(),prior.columns]],ignore_index=True)
    # Join on identity, never floating-point labels. Archived CSV observations
    # contain serialization rounding; verify their numerical agreement instead.
    query=reference.rename(columns={'observed':'reference_observed'}).merge(query,on=['date','region'],how='left',validate='one_to_one')
    if len(query)!=118385 or query.feature_index.isna().any():raise ValueError('Paired evaluation mismatch')
    np.testing.assert_allclose(query.observed,query.reference_observed,rtol=1e-9,atol=1e-9)
    query['observed']=query.reference_observed
    index=query.feature_index.to_numpy(dtype=int)
    point=prediction['point'][index];radius=query.region.map(radii).to_numpy();pad=query.region.map(pads).to_numpy()
    ranges=dict(baseline=(query.center,query.baseline_lower,query.baseline_upper),
        ridge_timestral=(query.center,query.hybrid_lower,query.hybrid_upper),
        boosted_conformal=(point,np.maximum(0.,point-radius),point+radius),
        boosted_quantile=(point,np.maximum(0.,low[index]-pad),high[index]+pad))
    frames=[]
    for model,(point,lo,hi) in ranges.items():
        frames.append(query[['date','region','observed','training_p80']].assign(model=model,predicted=np.asarray(point),lower=np.asarray(lo),upper=np.asarray(hi),
            period=np.where(query.date.dt.year.eq(2025),'2025','2026_Jan_Apr')))
    forecasts=pd.concat(frames,ignore_index=True)
    regional,summary=summarize(forecasts)
    # Preserve this fit's raw quantiles and learned correction, not just a leaderboard.
    raw=query[['date','region','observed']].assign(point=prediction['point'][index],q05=prediction['q05'][index],q95=prediction['q95'][index],padding=pad)
    raw.to_parquet(WORK/'raw_quantiles.parquet',index=False)
    forecasts.to_parquet(WORK/'forecasts.parquet',index=False)
    regional.to_csv(WORK/'regional_metrics.csv',index=False)
    seasonal,_=summarize(forecasts.assign(period=forecasts.date.dt.to_period('Q').astype(str)))
    seasonal.to_csv(WORK/'quarterly_metrics.csv',index=False)
    pd.DataFrame([dict(region=r,padding=pads[r],point_radius=radii[r]) for r in pads]).to_csv(WORK/'calibration.csv',index=False)
    gates={period:dict(mae=bool(models['boosted_quantile']['mae']<=models['ridge_timestral']['mae']),
        high_coverage=bool(models['boosted_quantile']['high_coverage']>=models['ridge_timestral']['high_coverage']),
        interval_score=bool(models['boosted_quantile']['interval_score']<=models['ridge_timestral']['interval_score'])) for period,models in summary.items()}
    result=dict(protocol=protocol,models=summary,timing=timing,gates=gates,
        gate_pass=all(all(g.values()) for g in gates.values()),raw_crossings=int((prediction['q05'][index]>prediction['q95'][index]).sum()),
        inputs=sources,files={name:digest(WORK/name) for name in ['protocol.json','raw_quantiles.parquet','forecasts.parquet','regional_metrics.csv','calibration.csv','quarterly_metrics.csv']},
        working_cache_sha256=digest(WORK/'panel.parquet'))
    (WORK/'comparison.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
    print(json.dumps(dict(models=summary,timing=timing,gates=gates),indent=2),flush=True)


if __name__=='__main__':main()
