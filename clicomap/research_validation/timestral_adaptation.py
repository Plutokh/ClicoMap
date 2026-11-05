"""Numerical contracts for bounded, chronological head-adaptation research."""
import numpy as np


def sample_weights(targets,thresholds,multiplier):
    y=np.asarray(targets,dtype=float);cut=np.asarray(thresholds,dtype=float)
    if y.ndim!=1 or y.shape!=cut.shape or not np.isfinite([y,cut]).all() or (y<0).any() or (cut<0).any() or multiplier<1:
        raise ValueError('Invalid high-event training weights')
    return np.where(y>cut,multiplier,1.).astype(np.float32)


def metrics(observed,quantiles,thresholds,levels):
    y=np.asarray(observed,dtype=float);q=np.asarray(quantiles,dtype=float);cut=np.asarray(thresholds,dtype=float)
    if q.shape!=(len(y),len(levels)) or y.shape!=cut.shape or not np.isfinite([y,cut]).all() or not np.isfinite(q).all() or (np.diff(q,axis=1)<-1e-6).any():
        raise ValueError('Invalid adaptation predictions')
    lo,point,hi=[q[:,list(levels).index(p)] for p in (.05,.5,.95)]
    high=y>cut;hit=(lo<=y)&(y<=hi)
    return dict(n=len(y),mae=float(np.abs(point-y).mean()),interval_score=float((hi-lo+20*np.maximum(lo-y,0)+20*np.maximum(y-hi,0)).mean()),
        width=float((hi-lo).mean()),coverage=float(hit.mean()),high_n=int(high.sum()),high_hits=int(hit[high].sum()),
        high_coverage=float(hit[high].mean()) if high.any() else None,high_bias=float((point-y)[high].mean()) if high.any() else None)


def eligible_checkpoint(candidate,original):
    if candidate['high_coverage'] is None or original['high_coverage'] is None:return False
    return candidate['mae']<=1.05*original['mae'] and candidate['high_coverage']>=original['high_coverage'] and candidate['interval_score']<=original['interval_score']


def fixed_center(center,quantiles,levels):
    q=np.asarray(quantiles,dtype=float);center=np.asarray(center,dtype=float)
    if q.shape!=(len(center),len(levels)) or not np.isfinite(q).all() or not np.isfinite(center).all() or (center<0).any() or (np.diff(q,axis=1)<-1e-6).any():
        raise ValueError('Invalid fixed-center range')
    median=q[:,list(levels).index(.5)]
    return np.maximum(0,center[:,None]+q-median[:,None])
