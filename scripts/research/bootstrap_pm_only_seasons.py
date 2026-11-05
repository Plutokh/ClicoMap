"""Paired seven-day blocks, preserving all districts on each sampled date."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from scripts.research.compare_timestral_pm25 import verify,digest,interval_score


def main():
    folder=ROOT/'data/pm_only_seasons/2026-11-04'
    study=json.loads((folder/'study.json').read_text(encoding='utf-8'))
    verify(folder/'paired_forecasts.parquet',study['paired_forecasts_sha256'])
    data=pd.read_parquet(folder/'paired_forecasts.parquet')
    calendar=pd.date_range('2026-05-01','2026-10-31');regions=sorted(data.region.unique())
    protocol=dict(block_days=7,draws=1000,seed=61,period='2026_May_Oct',
        method='paired non-circular moving blocks; dates shared by all models and districts',
        aggregation='MAE/interval-score: mean regional weighted mean; high coverage/bias: pooled high-case weighted mean')
    rng=np.random.default_rng(protocol['seed']);weights=np.zeros((protocol['draws'],len(calendar)))
    for draw in range(len(weights)):
        starts=rng.integers(0,len(calendar)-6,size=(len(calendar)+6)//7)
        indices=np.concatenate([np.arange(start,start+7) for start in starts])[:len(calendar)]
        weights[draw]=np.bincount(indices,minlength=len(calendar))
    if not np.all(weights.sum(axis=1)==len(calendar)):raise ValueError('Invalid date-block weights')
    reference=data[data.model.eq('persistence')].set_index(['region','date'])[['observed','training_p80']].sort_index()
    estimates={}
    with threadpool_limits(limits=4):
        for name,frame in data.groupby('model'):
            pd.testing.assert_frame_equal(frame.set_index(['region','date'])[['observed','training_p80']].sort_index(),reference)
            frame=frame.copy();high=frame.observed.gt(frame.training_p80)
            frame['mae']=(frame.predicted-frame.observed).abs()
            frame['interval_score']=interval_score(frame.observed,frame.lower,frame.upper)
            frame['high_n']=high.astype(float)
            frame['high_hits']=(frame.observed.between(frame.lower,frame.upper)&high).astype(float)
            frame['high_error']=(frame.predicted-frame.observed).where(high,0.)
            estimates[name]={}
            for field in ('mae','interval_score'):
                values=frame.pivot(index='date',columns='region',values=field).reindex(index=calendar,columns=regions).to_numpy()
                denominator=weights@np.isfinite(values).astype(float)
                means=np.divide(weights@np.nan_to_num(values),denominator,out=np.full_like(denominator,np.nan),where=denominator>0)
                estimates[name][field]=np.nanmean(means,axis=1)
            daily=frame.groupby('date')[['high_n','high_hits','high_error']].sum().reindex(calendar,fill_value=0.)
            denominator=weights@daily.high_n.to_numpy()
            for field,column in [('pooled_high_coverage','high_hits'),('pooled_high_bias','high_error')]:
                estimates[name][field]=np.divide(weights@daily[column].to_numpy(),denominator,out=np.full(len(weights),np.nan),where=denominator>0)
    pairs=[(name,'persistence') for name in ('timestral_28m','timestral_5m','persistence_timestral_28m','persistence_timestral_5m')]+[('timestral_5m','timestral_28m')]
    result={}
    for candidate,baseline in pairs:
        result[candidate+'_minus_'+baseline]={}
        for metric in estimates[candidate]:
            differences=estimates[candidate][metric]-estimates[baseline][metric]
            valid=np.isfinite(differences)
            point=study['metrics']['2026_May_Oct'][candidate][metric]-study['metrics']['2026_May_Oct'][baseline][metric]
            result[candidate+'_minus_'+baseline][metric]=dict(point=point,ci95=np.quantile(differences[valid],[.025,.975]).tolist(),valid_draws=int(valid.sum()))
    output=dict(protocol=protocol,comparisons=result,forecast_sha256=study['paired_forecasts_sha256'],producer_sha256=digest(Path(__file__)),
        limitations=['Only 12 distinct high-event dates; spatial case counts are not independent events.',
            'Conditional on frozen fits, selected seven-day blocks and provisional integer observations.',
            'Descriptive uncertainty after score inspection; not a fresh model-selection test or production guarantee.'])
    (folder/'bootstrap.json').write_bytes((json.dumps(output,indent=2,allow_nan=False)+'\n').encode())
    print(json.dumps(output,indent=2))


if __name__=='__main__':main()
