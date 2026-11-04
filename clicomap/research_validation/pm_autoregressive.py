"""Past-only PM features and chronological interval calibration diagnostics.

Calibration is empirical: dependent daily observations are not exchangeable,
and none of these ranges is a causal interval for a policy intervention.
"""
import math
import numpy as np
import pandas as pd


def features(series):
    if not isinstance(series.index,pd.DatetimeIndex) or series.index.has_duplicates or not series.index.is_monotonic_increasing:
        raise ValueError('Expected unique sorted daily observations')
    if len(series) and not series.index.equals(pd.date_range(series.index.min(),series.index.max())):
        raise ValueError('Reindex missing calendar days before creating lags')
    values=series.astype(float)
    if np.isinf(values).any() or values.dropna().lt(0).any():raise ValueError('Invalid PM observations')
    previous=values.shift(1)
    x=pd.DataFrame({f'lag_{lag}':values.shift(lag) for lag in (1,2,3,7,14,28)})
    for window in (3,7,14,28):x[f'mean_{window}']=previous.rolling(window,min_periods=1).mean()
    for window in (7,28):x[f'std_{window}']=previous.rolling(window,min_periods=2).std()
    x['ewm_7']=previous.ewm(span=7,min_periods=1).mean()
    x['trend_7']=previous-values.shift(7)
    x['missing_lags']=x[[f'lag_{lag}' for lag in (1,2,3,7,14,28)]].isna().sum(axis=1)
    for name,phase in [('annual',2*np.pi*x.index.dayofyear/365.2425),('weekday',2*np.pi*x.index.dayofweek/7)]:
        x[name+'_sin']=np.sin(phase);x[name+'_cos']=np.cos(phase)
    return x


def padding(observed,lower,upper,alpha=.1):
    arrays=[np.asarray(a,dtype=float) for a in (observed,lower,upper)]
    if any(a.ndim!=1 for a in arrays) or len({a.shape for a in arrays})!=1 or len(arrays[0])<60:
        raise ValueError('At least60 paired calibration days required')
    y,lo,hi=arrays
    if not np.isfinite(arrays).all() or (lo>hi).any() or not 0<alpha<1:raise ValueError('Invalid calibration interval')
    rank=math.ceil((len(y)+1)*(1-alpha))
    if rank>len(y):raise ValueError('Insufficient calibration days for requested tail')
    return float(np.sort(np.maximum.reduce([lo-y,y-hi,np.zeros(len(y))]))[rank-1])


def interval_metrics(frame):
    y=frame.observed.to_numpy(float);point=frame.predicted.to_numpy(float)
    lo=frame.lower.to_numpy(float);hi=frame.upper.to_numpy(float)
    if not len(y) or not np.isfinite([y,point,lo,hi]).all() or (lo<0).any() or (lo>point).any() or (point>hi).any():
        raise ValueError('Invalid paired forecasts')
    hit=(lo<=y)&(y<=hi);high=y>frame.training_p80.to_numpy(float);error=point-y
    score=hi-lo+20*np.maximum(lo-y,0)+20*np.maximum(y-hi,0)
    return dict(n=len(y),mae=float(np.abs(error).mean()),coverage=float(hit.mean()),width=float((hi-lo).mean()),
        interval_score=float(score.mean()),high_n=int(high.sum()),high_hits=int(hit[high].sum()),
        high_coverage=float(hit[high].mean()) if high.any() else None,
        high_bias=float(error[high].mean()) if high.any() else None,
        high_event_dates=int(frame.loc[high,'date'].nunique()))


def summarize(ledger):
    expected=None;rows=[];summary={}
    for (period,model),part in ledger.groupby(['period','model']):
        keys=part[['region','date']].sort_values(['region','date']).reset_index(drop=True)
        if keys.duplicated().any():raise ValueError('Duplicate forecast key')
        if expected is None or expected[0]!=period:expected=(period,keys)
        elif not expected[1].equals(keys):raise ValueError('Different paired evaluation cases')
        regional=[]
        for region,local in part.groupby('region'):
            metric=interval_metrics(local);regional.append(metric);rows.append(dict(period=period,model=model,region=region,**metric))
        total=interval_metrics(part)
        total.update(regions=len(regional),macro_mae=float(np.mean([r['mae'] for r in regional])),
            macro_interval_score=float(np.mean([r['interval_score'] for r in regional])))
        summary.setdefault(period,{})[model]=total
    return pd.DataFrame(rows),summary


def date_block_comparison(ledger,candidate,reference,*,repeats=1000,block=7,seed=66):
    """All regions on a date travel together; a spatial row is not an event."""
    if repeats<100 or block<1:raise ValueError('Invalid resampling procedure')
    a=ledger.loc[ledger.model.eq(candidate)].sort_values(['date','region'])
    b=ledger.loc[ledger.model.eq(reference)].sort_values(['date','region'])
    if len(a)==0 or not a[['date','region','observed','training_p80']].reset_index(drop=True).equals(b[['date','region','observed','training_p80']].reset_index(drop=True)):
        raise ValueError('Bootstrap requires identical paired labels')
    def terms(f):
        y=f.observed.to_numpy();lo=f.lower.to_numpy();hi=f.upper.to_numpy();high=y>f.training_p80.to_numpy()
        return pd.DataFrame(dict(date=f.date.to_numpy(),n=np.ones(len(f)),mae=np.abs(f.predicted-y),
            score=hi-lo+20*np.maximum(lo-y,0)+20*np.maximum(y-hi,0),high_n=high.astype(int),
            high_hits=(high & (lo<=y)&(y<=hi)).astype(int))).groupby('date').sum()
    left,right=terms(a),terms(b)
    calendar=pd.date_range(left.index.min(),left.index.max())
    left=left.reindex(calendar,fill_value=0).to_numpy();right=right.reindex(calendar,fill_value=0).to_numpy()
    def measure(x):
        totals=x.sum(axis=0)
        return np.array([totals[1]/totals[0],totals[2]/totals[0],totals[4]/totals[3] if totals[3] else np.nan])
    point=measure(left)-measure(right);rng=np.random.default_rng(seed);samples=[]
    for _ in range(repeats):
        starts=rng.integers(len(calendar),size=math.ceil(len(calendar)/block))
        indices=((starts[:,None]+np.arange(block))%len(calendar)).ravel()[:len(calendar)]
        samples.append(measure(left[indices])-measure(right[indices]))
    samples=np.asarray(samples);output={}
    for j,name in enumerate(('mae','interval_score','high_coverage')):
        finite=samples[:,j][np.isfinite(samples[:,j])]
        output[name]=dict(point=float(point[j]) if np.isfinite(point[j]) else None,
            ci95=np.quantile(finite,[.025,.975]).tolist() if len(finite) else None,valid_resamples=len(finite))
    return dict(candidate=candidate,reference=reference,repeats=repeats,block_days=block,seed=seed,metrics=output)
