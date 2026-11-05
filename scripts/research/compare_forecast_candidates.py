"""Fixed statistical and nonlinear candidates against the saved regional forecasts."""
import json
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from scripts.research.validate_timestral_hybrid import input_panel, combine
from scripts.research.compare_timestral_pm25 import interval_score
from clicomap.research_validation.normal_context import features, WEATHER
from clicomap.research_validation.policy_reliability import interval_radius

OUTPUT=ROOT/'tmp/planning/candidates59'


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    settings=dict(train_end='2024-06-30',calibration_start='2024-07-01',calibration_end='2024-12-31',
        evaluation_start='2026-01-01',evaluation_end='2026-04-30',
        tree=dict(max_iter=100,max_leaf_nodes=15,min_samples_leaf=80,l2_regularization=1.,early_stopping=False,random_state=59),
        ewma_alpha=.3,threads=4,note='Parameters fixed before fitting; 2026 has already been evaluated for the prior hybrid. Comparative research.')
    (OUTPUT/'protocol.json').write_text(json.dumps(settings,indent=2),encoding='utf-8')
    panel,sources,_=input_panel()
    feature_start=time.perf_counter()
    frames=[]
    for region,part in panel.groupby('sgg_code',sort=True):
        target,x=features(part[['date','pm25']],part[['date',*WEATHER]])
        x['region_index']=int(region)
        x['pm_lag3']=target.pm25.shift(3)
        x['pm_ewma']=target.pm25.shift(1).ewm(alpha=.3,min_periods=1).mean()
        x['observed']=target.pm25
        x['region']=region
        frames.append(x.rename_axis('date').reset_index())
    data=pd.concat(frames,ignore_index=True).sort_values(['region','date']).reset_index(drop=True)
    eligible=data.observed.notna() & data.pm_lag_1.notna()
    train=eligible & data.date.le(settings['train_end'])
    calibration=eligible & data.date.between(settings['calibration_start'],settings['calibration_end'])
    test=eligible & data.date.between(settings['evaluation_start'],settings['evaluation_end'])
    columns=[c for c in data if c not in ['observed','region','date']]
    x=data[columns].copy()
    x['region_index']=pd.Categorical(x.region_index).codes.astype(float)
    feature_seconds=time.perf_counter()-feature_start
    point={}
    costs={}
    start=time.perf_counter()
    point['weekly']=data.pm_lag_7.fillna(data.pm_lag_1).to_numpy()
    costs['weekly']=dict(fit_seconds=0.,predict_seconds=time.perf_counter()-start)
    start=time.perf_counter()
    point['ewma']=data.pm_ewma.to_numpy()
    costs['ewma']=dict(fit_seconds=0.,predict_seconds=time.perf_counter()-start)
    start=time.perf_counter()
    model=HistGradientBoostingRegressor(**settings['tree'],categorical_features=[columns.index('region_index')])
    with threadpool_limits(limits=4):
        model.fit(x.loc[train],data.loc[train,'observed'])
        trained=time.perf_counter()
        point['boosted']=np.maximum(0.,model.predict(x))
    costs['boosted']=dict(fit_seconds=trained-start,predict_seconds=time.perf_counter()-trained)
    query=data.loc[test,['date','region','observed']].copy()
    query=query.merge(pd.read_parquet(ROOT/'data/timestral_hybrid/2026-11-03/forecast_days.parquet'),
        on=['region','date','observed'],validate='one_to_one',how='left')
    if query.center.isna().any():
        raise ValueError('Paired baseline missing')
    ranges={'baseline':(query.center.to_numpy(),query.baseline_lower.to_numpy(),query.baseline_upper.to_numpy()),
            'ridge_timestral':(query.center.to_numpy(),query.hybrid_lower.to_numpy(),query.hybrid_upper.to_numpy())}
    for name,values in point.items():
        radii={}
        for region,part in data.loc[calibration].groupby('region'):
            radii[region]=interval_radius(part.observed-values[part.index])
        prediction=values[np.flatnonzero(test)]
        radius=query.region.map(radii).to_numpy()
        ranges[name]=(prediction,np.maximum(0.,prediction-radius),prediction+radius)
    boosted=ranges['boosted'][0]
    low,high=combine(boosted,query[['q05','q50','q95']].to_numpy())
    ranges['boosted_timestral']=(boosted,low,high)
    rows=[]
    predictions=[]
    for name,(predicted,lower,upper) in ranges.items():
        frame=query[['date','region','observed','training_p80']].assign(model=name,predicted=predicted,lower=lower,upper=upper)
        predictions.append(frame)
        for region,part in frame.groupby('region'):
            error=part.predicted-part.observed
            high=part.observed.gt(part.training_p80)
            hit=part.observed.between(part.lower,part.upper)
            rows.append(dict(model=name,region=region,n=len(part),mae=error.abs().mean(),bias=error.mean(),
                high_n=int(high.sum()),high_bias=error[high].mean(),coverage=hit.mean(),high_coverage=hit[high].mean(),
                width=(part.upper-part.lower).mean(),interval_score=interval_score(part.observed,part.lower,part.upper).mean()))
    scores=pd.DataFrame(rows)
    summary={}
    for name,part in scores.groupby('model'):
        summary[name]=dict(mae=part.mae.mean(),high_bias=part.high_bias.median(),coverage=part.coverage.median(),
            high_coverage=part.high_coverage.median(),width=part.width.mean(),interval_score=part.interval_score.mean())
    scores.to_csv(OUTPUT/'regional_metrics.csv',index=False)
    pd.concat(predictions,ignore_index=True).to_parquet(OUTPUT/'predictions.parquet',index=False)
    result=dict(protocol=settings,models=summary,timing=costs,feature_seconds=feature_seconds,
                timing_scope='Feature construction shared across candidates, boosted prediction covers all historical rows; no loading time. Statistical times cover extraction of precomputed lag/ewma features.',
                inputs=sources)
    (OUTPUT/'comparison.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(dict(models=summary,timing=costs),indent=2),flush=True)


if __name__=='__main__':
    main()
