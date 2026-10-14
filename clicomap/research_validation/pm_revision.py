"""Past-only PM feature revision and paired evaluation; no policy causal model."""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from .normal_context import features, WEATHER
from .policy_reliability import Ridge, interval_radius, metrics

VERSION = 'pm_revision_v1'
BLOCKS = {'1': (1,), '2': (2,), '3_4': (3,4), '5_7': (5,6,7)}
GASES = {'no2_ppb': ('state_no2_day_lag1',1000.),
         'co_ppm': ('state_co_day_lag1',1.), 'o3_ppb': ('state_o3_day_lag1',1000.)}
MOMENTUM = ('state_pm_late6_lag1','state_pm_early6_lag1','state_pm_max_hour_lag1',
            'state_pm_late_minus_early_lag1')
CANDIDATES = {'daily_hgb':('daily',31), 'momentum_hgb':('momentum',31),
              'extended_hgb':('extended',31), 'extended_hgb_deeper':('extended',63)}


def neighbor_context(panel, geo):
    """Fixed nearest <=5 centroids within 75km, excluding self; require all peers."""
    geo=geo.copy();geo['sgg_code']=geo.sgg_code.astype(str).str.zfill(5)
    if geo.sgg_code.duplicated().any():
        raise ValueError('Duplicate region geometry')
    centers=geo.set_index('sgg_code').to_crs(5179).geometry.centroid
    matrix=panel.pivot(index='date',columns='sgg_code',values='pm25').sort_index()
    membership,rows={},[]
    for code in matrix:
        if code not in centers.index:
            raise ValueError('Missing region geometry')
        distance=centers.distance(centers.loc[code])/1000
        peers=distance.loc[(distance<=75)&(distance.index!=code)].sort_values(kind='stable').index[:5].tolist()
        membership[code]=peers
        series=matrix.reindex(columns=peers)
        mean=series.mean(axis=1).where(series.notna().all(axis=1)) if peers else pd.Series(np.nan,index=matrix.index)
        rows.append(pd.DataFrame(dict(sgg_code=code,date=matrix.index,neighbor_pm25=mean.to_numpy(),
                                     geo_x_km=centers.loc[code].x/1000,geo_y_km=centers.loc[code].y/1000)))
    return pd.concat(rows,ignore_index=True),membership


def expanded_inputs(panel, intraday, geo):
    """All measurement predictors use t-1 or earlier; no compression of gaps."""
    for frame in (panel,intraday):
        if frame.duplicated(['sgg_code','date']).any() or pd.to_datetime(frame.date,errors='coerce').isna().any():
            raise ValueError('Unique valid region/date required')
    history=intraday.copy(deep=True)
    for key in (*MOMENTUM,*(c for c,_ in GASES.values())):
        values=pd.to_numeric(history[key],errors='coerce').replace([np.inf,-np.inf],np.nan)
        history[key]=values if key=='state_pm_late_minus_early_lag1' else values.where(values.ge(0))
    neighbors,membership=neighbor_context(panel,geo)
    panel=panel.merge(neighbors,on=['sgg_code','date'],validate='one_to_one')
    designs,contexts,groups=[],[],None
    for code,local in panel.groupby('sgg_code',sort=True):
        local=local.sort_values('date').set_index('date')
        local=local.reindex(pd.date_range(local.index.min(),local.index.max(),name='date'))
        target,base=features(local.reset_index()[['date','pm25']],local.reset_index()[['date',*WEATHER]])
        x=base.copy()
        x['pm_lag_3']=target.pm25.shift(3)
        x['pm_prior_ewm_7']=target.pm25.shift(1).ewm(span=7,min_periods=7).mean()
        for key in ('u10_ms','v10_ms','dewpoint_temperature_2m_c'):
            x[key+'_lag_1']=local[key].shift(1)
        for key in ('pblh_m','precipitation_mm'):
            x['log_'+key+'_lag_1']=np.log1p(base[key+'_lag_1'])
        for key in ('geo_x_km','geo_y_km'):
            x[key]=local[key].iloc[0]
        daily=list(x)
        lagged=history.loc[history.sgg_code.eq(code)].set_index('date').reindex(local.index)
        for key in MOMENTUM:
            x[key]=lagged[key]
        x['late6_minus_prior_daily']=lagged.state_pm_late6_lag1-x.pm_lag_1
        momentum=list(x)
        context=local[['pm25',*WEATHER,'dewpoint_temperature_2m_c','neighbor_pm25']].copy()
        for key,(source,multiplier) in GASES.items():
            # The intraday ledger is ALREADY source-day+1. Restore day before
            # shifting again to avoid both same-day leakage and a double lag.
            observed=history.loc[history.sgg_code.eq(code),['date',source]].copy()
            observed['date']=pd.to_datetime(observed.date)-pd.Timedelta(days=1)
            context[key]=observed.set_index('date')[source].reindex(local.index)*multiplier
        restored=history.loc[history.sgg_code.eq(code),['date',*MOMENTUM]].copy()
        restored['date']=pd.to_datetime(restored.date)-pd.Timedelta(days=1)
        context['late_pm25']=restored.set_index('date').state_pm_late6_lag1.reindex(local.index)
        context['dewpoint_depression_c']=local.temperature_2m_c-local.dewpoint_temperature_2m_c
        for key in (*GASES,'neighbor_pm25',*WEATHER,'dewpoint_temperature_2m_c','dewpoint_depression_c'):
            for label,lags in BLOCKS.items():
                if key in WEATHER and label=='1':
                    continue
                columns=pd.concat([context[key].shift(lag) for lag in lags],axis=1)
                x[key+'@'+label]=columns.mean(axis=1).where(columns.notna().all(axis=1))
        groups={'daily':daily,'momentum':momentum,'extended':list(x)}
        designs.append(x.assign(sgg_code=code,date=x.index,observed=target.pm25.to_numpy()).reset_index(drop=True))
        contexts.append(context.assign(sgg_code=code,date=context.index).reset_index(drop=True))
    return pd.concat(designs,ignore_index=True),pd.concat(contexts,ignore_index=True),groups,membership


def time_masks(frame, year):
    dates=pd.DatetimeIndex(frame.date)
    eligible=frame.observed.notna() & frame.pm_lag_1.notna()
    return dict(fit=eligible & (dates.year<=year-2),
        select=eligible & (dates.year==year-1) & (dates.month<=6),
        calibrate=eligible & (dates.year==year-1) & (dates.month>=7),
        test=eligible & (dates.year==year))


def pooled_candidate(frame,columns,fit_mask,query_mask,leaf_nodes):
    """No shuffled early stopping; equal region weights learned only from fit."""
    train=frame.loc[fit_mask]
    counts=train.groupby('sgg_code').sgg_code.transform('size')
    weights=1/counts.to_numpy();weights*=len(train)/weights.sum()
    model=HistGradientBoostingRegressor(learning_rate=.07,max_iter=140,
        max_leaf_nodes=leaf_nodes,min_samples_leaf=100,l2_regularization=10.,
        early_stopping=False,random_state=1729)
    model.fit(train[columns],train.observed,sample_weight=weights)
    return np.maximum(0.,model.predict(frame.loc[query_mask,columns])),model


def baseline_validation(frame, selection):
    """Validation predictions for the old preselected family, fit only to fit."""
    selected=selection['model']
    columns=[c for c in frame if c.startswith('pm_') or c.startswith('season_') or c=='weekend'
             or c.endswith('_lag_1') and c not in MOMENTUM]
    # Use the exact frozen original/augmented feature ordering, not new columns.
    columns=[c for c in columns if '@' not in c]
    if selected=='ridge_original_features':
        columns=[c for c in columns if c not in ('pm_lag_3','pm_prior_ewm_7','u10_ms_lag_1','v10_ms_lag_1',
            'dewpoint_temperature_2m_c_lag_1','log_pblh_m_lag_1','log_precipitation_mm_lag_1')]
    return columns


def select_before_test(validation, candidates):
    """Choose by paired prior-period MAE; deterministic tie prefers baseline."""
    eligible=validation[['observed',*candidates]].notna().all(axis=1)
    if eligible.sum()<90:
        raise ValueError('At least 90 paired pre-test validation days required')
    losses={key:float((validation.loc[eligible,key]-validation.loc[eligible,'observed']).abs().mean()) for key in candidates}
    chosen=min(losses,key=lambda name:(losses[name],name!='baseline',name))
    return chosen,losses


def paired_summary(frame, old='baseline', new='revision'):
    paired=frame.loc[frame[['observed',old,new]].notna().all(axis=1)]
    rows=[]
    for region,local in paired.groupby('sgg_code',sort=True):
        before=metrics(local.observed,local[old]);after=metrics(local.observed,local[new])
        rows.append(dict(region=region,n=len(local),old_mae=before['mae'],new_mae=after['mae'],
            old_rmse=before['rmse'],new_rmse=after['rmse'],old_bias=before['bias'],new_bias=after['bias']))
    table=pd.DataFrame(rows)
    if table.empty:
        raise ValueError('No paired region-days')
    before,after=float(table.old_mae.mean()),float(table.new_mae.mean())
    return dict(region_count=len(table),paired_days=len(paired),old_mae=before,new_mae=after,
        mae_change=after-before,improvement_percent=100*(before-after)/before if before else None,
        better_regions=int(table.new_mae.lt(table.old_mae-1e-10).sum()),
        worse_regions=int(table.new_mae.gt(table.old_mae+1e-10).sum()),
        equal_regions=int(np.isclose(table.new_mae,table.old_mae,rtol=0,atol=1e-10).sum()),
        old_rmse=float(table.old_rmse.mean()),new_rmse=float(table.new_rmse.mean())),table


def date_block_interval(frame,block=14,repeats=2000):
    """Paired equal-region MAE gain, resample whole dates retaining spatial ties."""
    paired=frame.loc[frame[['observed','baseline','revision']].notna().all(axis=1)].copy()
    counts=paired.groupby('sgg_code')['observed'].transform('size')
    paired['gain']=((paired.observed-paired.baseline).abs()-(paired.observed-paired.revision).abs())/counts
    values=paired.groupby('date').gain.sum().reindex(pd.date_range(paired.date.min(),paired.date.max()),fill_value=0).to_numpy()
    values=values*(len(values)/paired.sgg_code.nunique())
    rng=np.random.default_rng(1729+block);n=len(values)
    starts=rng.integers(0,n,size=(repeats,int(np.ceil(n/block))))
    indices=(starts[:,:,None]+np.arange(block))%n
    means=values[indices.reshape(repeats,-1)[:,:n]].mean(axis=1)
    return dict(block_days=block,repeats=repeats,point_gain=float(values.mean()),
                low_95=float(np.quantile(means,.025)),high_95=float(np.quantile(means,.975)),
                interpretation='paired_date_block_bootstrap_not_causal_or_prospective')
