"""Paired date-block uncertainty; regions share sampled dates in each draw."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from scripts.research.compare_timestral_pm25 import digest,interval_score,verify


def main():
    directory=ROOT/'data/quantile_forecasts/2026-11-04'
    receipt=json.loads((directory/'comparison.json').read_text(encoding='utf-8'))
    verify(directory/'forecasts.parquet',receipt['files']['forecasts.parquet'])
    data=pd.read_parquet(directory/'forecasts.parquet')
    protocol=dict(block_days=7,draws=1000,seed=61,method='paired non-circular moving blocks of dates shared across all regions; regional summary matches comparison.json')
    rng=np.random.default_rng(protocol['seed']);result={}
    with threadpool_limits(limits=4):
        for period,group in data.groupby('period'):
            calendar=pd.date_range(group.date.min(),group.date.max());regions=sorted(group.region.unique())
            weights=np.zeros((protocol['draws'],len(calendar)))
            for draw in range(len(weights)):
                starts=rng.integers(0,len(calendar)-6,size=(len(calendar)+6)//7)
                sample=np.concatenate([np.arange(start,start+7) for start in starts])[:len(calendar)]
                weights[draw]=np.bincount(sample,minlength=len(calendar))
            estimates={}
            for name in ('ridge_timestral','boosted_quantile'):
                frame=group.loc[group.model.eq(name)].copy()
                frame['mae']=(frame.predicted-frame.observed).abs()
                frame['interval_score']=interval_score(frame.observed,frame.lower,frame.upper)
                high=frame.observed.gt(frame.training_p80)
                frame['high_coverage']=frame.observed.between(frame.lower,frame.upper).astype(float).where(high)
                frame['high_bias']=(frame.predicted-frame.observed).where(high)
                estimates[name]={}
                for field in ('mae','interval_score','high_coverage','high_bias'):
                    values=frame.pivot(index='date',columns='region',values=field).reindex(index=calendar,columns=regions).to_numpy()
                    denom=weights@np.isfinite(values).astype(float)
                    means=np.divide(weights@np.nan_to_num(values),denom,out=np.full_like(denom,np.nan),where=denom>0)
                    estimates[name][field]=(np.nanmedian if field.startswith('high_') else np.nanmean)(means,axis=1)
            result[period]={field:dict(quantile_minus_timestral_ci95=np.quantile(estimates['boosted_quantile'][field]-estimates['ridge_timestral'][field],[.025,.975]).tolist())
                for field in estimates['ridge_timestral']}
    output=dict(protocol=protocol,periods=result,forecast_sha256=receipt['files']['forecasts.parquet'],
        limitation='Diagnostics on previously inspected periods; conditional on the frozen fits, chosen seven-day block length and recorded historical observations. Not a fresh model selection test or production guarantee.')
    (directory/'bootstrap.json').write_text(json.dumps(output,indent=2),encoding='utf-8')
    print(json.dumps(output,indent=2))


if __name__=='__main__':main()
