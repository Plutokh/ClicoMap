"""Controlled additions to archived v4, with past-only rolling residual ranges.

v4 uses target-day realized ERA5. These are retrospective hindcasts, not issued
forecasts. Original frozen features, learner and artifacts are never modified.
"""
from collections import deque
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

CONFIGS=('v4_lags','v4_lags_peak')
BLOCKS={'2':(2,), '3_4':(3,4), '5_7':(5,6,7)}
WEATHER=('temperature_2m_c','dewpoint_temperature_2m_c','u10_ms','v10_ms','pblh_m','precipitation_mm')
STATE=('state_no2_day_lag1','state_co_day_lag1','state_o3_day_lag1','state_pm_late6_lag1')


def shifted(frame,key,days):
    if days<0:raise ValueError('Future inputs are not permitted')
    if not days:return frame[key].copy()
    series=frame.set_index(['sgg_code','date'])[key].copy()
    series.index=pd.MultiIndex.from_arrays([series.index.get_level_values(0),
        series.index.get_level_values(1)+pd.Timedelta(days=days)],names=['sgg_code','date'])
    return pd.Series(series.reindex(pd.MultiIndex.from_frame(frame[['sgg_code','date']])).to_numpy(),index=frame.index)


def add_inputs(frame):
    if frame.duplicated(['sgg_code','date']).any():raise ValueError('Unique region/calendar date required')
    out=frame.copy(deep=True)
    # State columns are already source-day+1; weather is contemporaneous in v4.
    for key in (*STATE,'pm_lag1','pm_neighbor_lag1','pm_upwind_lag1',*WEATHER):
        for block,lags in BLOCKS.items():
            offset=1 if key in (*STATE,'pm_lag1','pm_neighbor_lag1','pm_upwind_lag1') else 0
            values=pd.concat([shifted(frame,key,k-offset) for k in lags],axis=1)
            out['extra_'+key+'@'+block]=values.mean(axis=1).where(values.notna().all(axis=1))
    out['extra_late_daily_gap']=frame.state_pm_late6_lag1-frame.pm_lag1
    out['extra_neighbor_daily_gap']=frame.pm_neighbor_lag1-frame.pm_lag1
    out['extra_upwind_daily_gap']=frame.pm_upwind_lag1-frame.pm_lag1
    for key in STATE:
        out['extra_'+key+'_change']=frame[key]-shifted(frame,key,1)
    return out,[c for c in out if c.startswith('extra_')]


def fit_point(train,columns,name):
    if name not in CONFIGS or train.date.nunique()<365:raise ValueError('Invalid declared candidate or training history')
    if not np.isfinite(train.pm25).all() or train.pm25.lt(0).any():raise ValueError('Invalid training outcomes')
    # Learner matches v4 exactly. The second candidate separately tests a mild
    # training-loss change; its gain is never called a feature-only effect.
    model=HistGradientBoostingRegressor(loss='poisson',learning_rate=.07,max_iter=220,
        max_leaf_nodes=31,min_samples_leaf=80,l2_regularization=5,early_stopping=False,
        categorical_features=['region_id','province_id'],random_state=1926)
    weights=None
    if name=='v4_lags_peak':
        weights=np.where(train.pm25.ge(35)|((train.pm25-train.pm_lag1).ge(10)),1.5,1.)
    with threadpool_limits(limits=4):model.fit(train[columns],train.pm25,sample_weight=weights)
    return model


def point_metrics(frame,key):
    good=frame[['pm25',key]].notna().all(axis=1);q=frame.loc[good]
    error=q[key]-q.pm25
    regional=error.abs().groupby(q.sgg_code).mean()
    return dict(n=len(q),regions=q.sgg_code.nunique(),mae=float(error.abs().mean()),
        rmse=float(np.sqrt(np.mean(error**2))),bias=float(error.mean()),
        equal_region_mae=float(regional.mean())) if len(q) else dict(n=0,regions=0,mae=None,rmse=None,bias=None,equal_region_mae=None)


def groups(frame):
    return dict(all=pd.Series(True,index=frame.index),high_35=frame.pm25.ge(35),
        high_training_p80=frame.pm25.gt(frame.training_p80),
        abrupt_10=(frame.pm25-frame.pm_lag1).ge(10),
        high_abrupt=frame.pm25.ge(35)&(frame.pm25-frame.pm_lag1).ge(10),
        winter=frame.date.dt.month.isin([12,1,2]),summer=frame.date.dt.month.isin([6,7,8]))


def choose(development):
    if set(development.test_year.unique())!={2023,2024}:
        raise ValueError('Selection requires only the declared development years')
    rows=[]
    for key in ('v4',*CONFIGS):
        losses=[];allowed=True
        for year,fold in development.groupby('test_year'):
            baseline=point_metrics(fold,'v4');candidate=point_metrics(fold,key)
            allowed &= candidate['mae']<=baseline['mae']*1.02 and candidate['rmse']<=baseline['rmse']*1.02
            score=0.
            for group,weight in [('all',.35),('high_35',.35),('abrupt_10',.30)]:
                mask=groups(fold)[group]
                score+=weight*point_metrics(fold.loc[mask],key)['mae']/point_metrics(fold.loc[mask],'v4')['mae']
            losses.append(score)
        rows.append(dict(model=key,eligible=bool(allowed),development_score=float(np.mean(losses))))
    winner=min((r for r in rows if r['eligible']),key=lambda r:(r['development_score'],r['model']!='v4',r['model']))
    return winner['model'],rows


def _regime(frame):
    signal=np.fmax(frame.v4.to_numpy(),frame.state_pm_late6_lag1.to_numpy())
    level=np.digitize(signal,[35.,75.])
    rise=(frame.state_pm_late6_lag1-frame.pm_lag1).ge(10).to_numpy()
    return level*2+rise.astype(int)


def _quantiles(history,keys):
    grouped=history.groupby(keys,dropna=False).error
    values=grouped.quantile([.05,.95],interpolation='nearest').unstack()
    values.columns=['lo','hi'];values['n']=grouped.count()
    return values


def rolling_ranges(previous,test,point,*,window_days=365):
    """Forecast every region of a day before appending any of that day's labels.

    Historical residuals MUST originate in earlier-year out-of-sample models.
    Refits and temporal dependence mean these are empirical rolling ranges,
    without a split-conformal or conditional-coverage guarantee.
    """
    required={'sgg_code','date','pm25','v4',point,'state_pm_late6_lag1','pm_lag1','train_end'}
    if any(not required<=set(frame) for frame in (previous,test)):raise ValueError('Range inputs incomplete')
    for frame in (previous,test):
        if frame.duplicated(['sgg_code','date']).any():raise ValueError('Duplicate range rows')
        if not pd.to_datetime(frame.train_end).lt(frame.date).all():raise ValueError('In-sample residual source')
    if previous.date.max()>=test.date.min():raise ValueError('Calibration must precede query dates')
    history=previous.copy(deep=True);query=test.copy(deep=True)
    for f in (history,query):
        f['province']=f.sgg_code.str[:2];f['regime']=_regime(f)
        f['error']=f.pm25-f[point]
    batches=deque([history]);output=[]
    for day,current in query.groupby('date',sort=True):
        cutoff=day-pd.Timedelta(days=window_days)
        while batches and batches[0].date.max()<cutoff:batches.popleft()
        past=pd.concat(batches,ignore_index=True)
        past=past.loc[past.date.ge(cutoff)&past.date.lt(day)&past.error.notna()]
        if past.empty:raise ValueError('No past-only calibration residuals')
        regional=past.groupby('sgg_code').error.agg(n='count',radius=lambda s:s.abs().quantile(.9,interpolation='higher'))
        global_radius=float(past.error.abs().quantile(.9,interpolation='higher'))
        tables=[(_quantiles(past,['sgg_code','regime']),['sgg_code','regime'],60,'region_regime'),
                (_quantiles(past,['province','regime']),['province','regime'],120,'province_regime'),
                (_quantiles(past,['regime']),['regime'],200,'national_regime'),
                (_quantiles(past,['sgg_code']),['sgg_code'],60,'region'),
                (_quantiles(past,['province']),['province'],120,'province')]
        base_lo=float(past.error.quantile(.05));base_hi=float(past.error.quantile(.95))
        q=current.copy();q['calibration_end']=past.date.max();q['calibration_start']=past.date.min()
        q['static_lower']=np.maximum(0,q[point]-q.sgg_code.map(regional.radius).fillna(global_radius))
        q['static_upper']=q[point]+q.sgg_code.map(regional.radius).fillna(global_radius)
        q['context_lower']=np.maximum(0,q[point]+base_lo);q['context_upper']=np.maximum(0,q[point]+base_hi)
        q['calibration_group']='national';q['calibration_n']=len(past)
        remaining=pd.Series(True,index=q.index)
        for table,keys,minimum,label in tables:
            index=pd.MultiIndex.from_frame(q[keys]) if len(keys)>1 else pd.Index(q[keys[0]])
            aligned=table.reindex(index).set_axis(q.index)
            valid=remaining&aligned.n.ge(minimum)
            q.loc[valid,'context_lower']=np.maximum(0,q.loc[valid,point]+aligned.loc[valid,'lo'])
            q.loc[valid,'context_upper']=np.maximum(0,q.loc[valid,point]+aligned.loc[valid,'hi'])
            q.loc[valid,'calibration_n']=aligned.loc[valid,'n'];q.loc[valid,'calibration_group']=label
            remaining &= ~valid
        output.append(q.drop(columns=['province','regime','error']))
        batches.append(current)
    return pd.concat(output,ignore_index=True)


def range_metrics(frame,point,lower,upper,alpha=.1):
    q=frame.loc[frame[['pm25',point,lower,upper]].notna().all(axis=1)]
    if q.empty:return dict(n=0,coverage=None,mean_width=None,interval_score=None)
    y=q.pm25;lo=q[lower];hi=q[upper]
    if (lo>hi).any():raise ValueError('Invalid interval')
    score=hi-lo+2/alpha*(lo-y).clip(lower=0)+2/alpha*(y-hi).clip(lower=0)
    return dict(n=len(q),coverage=float(y.between(lo,hi).mean()),mean_width=float((hi-lo).mean()),interval_score=float(score.mean()))
