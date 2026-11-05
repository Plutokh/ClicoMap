"""Fixed scores/selector for the registered experiment; never tune on outer data."""
import math
import numpy as np


def repaired(q,levels):
    values=np.asarray(q,dtype=float)
    if values.ndim!=2 or values.shape[1]!=len(levels) or not np.isfinite(values).all():raise ValueError('Finite quantile matrix required')
    indices=[next(i for i,v in enumerate(levels) if math.isclose(v,l,abs_tol=1e-9)) for l in (.05,.5,.95)]
    selected=np.maximum(0,values[:,indices])
    return selected.min(axis=1),selected[:,1],selected.max(axis=1)


def metrics(frame):
    n=len(frame)
    if not n:return dict(n=0,dates=0,mae=None,rmse=None,bias=None,under_rate=None,coverage=None,hits=0,width=None,interval_score=None)
    y=frame.observed.to_numpy(float);point=frame.predicted.to_numpy(float);lo=frame.lower.to_numpy(float);hi=frame.upper.to_numpy(float)
    if not np.isfinite([y,point,lo,hi]).all() or (lo<0).any() or (lo>point).any() or (point>hi).any():raise ValueError('Invalid paired forecast range')
    error=point-y;hit=(lo<=y)&(y<=hi)
    return dict(n=n,dates=int(frame.date.nunique()),mae=float(abs(error).mean()),rmse=float(np.sqrt(np.square(error).mean())),
        bias=float(error.mean()),under_rate=float((error<0).mean()),coverage=float(hit.mean()),hits=int(hit.sum()),width=float((hi-lo).mean()),
        interval_score=float((hi-lo+20*np.maximum(lo-y,0)+20*np.maximum(y-hi,0)).mean()))


def subsets(frame):
    return dict(all=frame.observed.notna(),P80=frame.observed.gt(frame.training_p80),over35=frame.observed.gt(35),onset35=frame.observed.gt(35)&frame.previous.le(35))


def select(ledger,protocol):
    spec=protocol['selection'];base=ledger.loc[ledger.model.eq(spec['reference'])];reference=metrics(base)
    if base.empty or base[['region','date']].duplicated().any():raise ValueError('Unique nonempty paired selection cases required')
    high=metrics(base.loc[base.observed.gt(35)]);eligible=[];checks=[]
    for name in spec['quantile_candidates']:
        local=ledger.loc[ledger.model.eq(name)]
        if not local[['region','date','observed']].reset_index(drop=True).equals(base[['region','date','observed']].reset_index(drop=True)):raise ValueError('Selection cases differ across candidates')
        score=metrics(local);event=metrics(local.loc[local.observed.gt(35)])
        gates=dict(sufficient_high_dates=high['dates']>=3,mae=score['mae']<=1.05*reference['mae'],
            high_coverage=event['coverage'] is not None and event['coverage']>=high['coverage'],interval_score=score['interval_score']<=reference['interval_score'])
        checks.append(dict(model=name,gates=gates,score=score,over35=event))
        if all(gates.values()):eligible.append((score['interval_score'],spec['quantile_candidates'].index(name),name))
    return dict(model=min(eligible)[2] if eligible else spec['reference'],reference=spec['reference'],reference_score=reference,reference_over35=high,
        candidates=checks,refit=False,source_split='selection',outer_targets_used=False)
