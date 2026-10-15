"""Residual diagnostics and expanded conditional lags, never causal attribution."""
import numpy as np
import pandas as pd
from .input_dynamics import lag_design

UNITS={'pm25':'µg/m³','late_pm25':'µg/m³','neighbor_pm25':'µg/m³',
    'wind_speed_mean_ms':'m/s','pblh_m':'m','precipitation_mm':'mm/day',
    'temperature_2m_c':'°C','dewpoint_temperature_2m_c':'°C','no2_ppb':'ppb','co_ppm':'ppm','o3_ppb':'ppb',
    'u10_ms':'m/s','v10_ms':'m/s','early_pm25':'µg/m³','max_hour_pm25':'µg/m³'}


def conditional_lags(values,fit_end='2023-12-31',hac_days=14):
    """Expanded OLS with calendar-day HAC; do not report nonidentified effects."""
    values=values.loc[:fit_end].copy()
    x=lag_design(values)
    good=x.notna().all(axis=1)&values.pm25.notna()
    if good.sum()<365:
        return pd.DataFrame(),dict(n=int(good.sum()),status='insufficient_complete_days')
    z=np.column_stack([np.ones(len(x)),x.to_numpy()]);valid=z[good]
    rank=np.linalg.matrix_rank(valid)
    if rank<valid.shape[1] or good.sum()<=rank:
        return pd.DataFrame(),dict(n=int(good.sum()),status='nonidentified_design',rank=int(rank),columns=valid.shape[1])
    coef=np.linalg.lstsq(valid,values.pm25.loc[good],rcond=None)[0]
    bread=np.linalg.pinv(valid.T@valid)
    score=np.zeros_like(z);score[good]=valid*(values.pm25.loc[good].to_numpy()-valid@coef)[:,None]
    meat=score.T@score
    for lag in range(1,hac_days+1):
        cross=score[lag:].T@score[:-lag]
        meat+=(1-lag/(hac_days+1))*(cross+cross.T)
    covariance=bread@meat@bread*good.sum()/(good.sum()-rank)
    sd=np.sqrt(np.maximum(0.,np.diag(covariance)))
    standardized=valid[:,1:].std(axis=0)
    condition=float(np.linalg.cond(np.column_stack([np.ones(len(valid)),
        (valid[:,1:]-valid[:,1:].mean(axis=0))/np.where(standardized>1e-10,standardized,1)])))
    rows=[]
    for i,name in enumerate(x,start=1):
        if '@' not in name:continue
        field,block=name.split('@')
        rows.append(dict(predictor=field,target='pm25',lag_block=block,coefficient=float(coef[i]),
            low_95=float(coef[i]-1.95996398454*sd[i]),high_95=float(coef[i]+1.95996398454*sd[i]),
            n=int(good.sum()),fit_end=fit_end,hac_days=hac_days,predictor_unit=UNITS[field],
            standardized_design_condition=condition,interpretation='conditional_association_not_causal_or_multiple_testing_adjusted'))
    return pd.DataFrame(rows),dict(n=int(good.sum()),status='estimated',rank=int(rank),columns=valid.shape[1],condition=condition)


def diagnostic_signals(design,context):
    columns=['sgg_code','date','observed','pm_lag_1','pm_lag_2','state_pm_late6_lag1',
        'state_pm_early6_lag1','state_pm_late_minus_early_lag1','late6_minus_prior_daily',
        'neighbor_pm25@1','neighbor_pm25@2','wind_speed_mean_ms_lag_1','pblh_m_lag_1',
        'temperature_2m_c_lag_1','no2_ppb@1','co_ppm@1','o3_ppb@1']
    joined=design[columns].merge(context[['sgg_code','date','wind_speed_mean_ms','pblh_m','temperature_2m_c']],
        on=['sgg_code','date'],validate='one_to_one')
    joined['late_daily_gap_abs']=joined.late6_minus_prior_daily.abs()
    joined['neighbor_daily_gap_abs']=(joined['neighbor_pm25@1']-joined.pm_lag_1).abs()
    joined['daily_pm_change_abs']=(joined.pm_lag_1-joined.pm_lag_2).abs()
    # These use target-day realized weather and are explanation-only. Never
    # pass them to the next-day prediction design.
    joined['realized_wind_change_abs']=(joined.wind_speed_mean_ms-joined.wind_speed_mean_ms_lag_1).abs()
    joined['realized_pblh_change_abs']=(joined.pblh_m-joined.pblh_m_lag_1).abs()
    return joined


SIGNALS={'late_daily_gap_abs':('전날 늦은 농도와 일평균의 차이','prior_only'),
    'neighbor_daily_gap_abs':('전날 주변 농도와 지역 농도의 차이','prior_only'),
    'daily_pm_change_abs':('전날까지의 일평균 급변(기존 입력에도 있음)','prior_only'),
    'realized_wind_change_abs':('당일 실제 풍속 급변','retrospective_only'),
    'realized_pblh_change_abs':('당일 실제 혼합 높이 급변','retrospective_only')}


def error_contrasts(predictions,signals):
    """Descriptive overlap with old failures; not estimates of their causes."""
    tables=[];thresholds=[]
    for year,local in predictions.groupby('test_year'):
        joined=local.merge(signals,on=['sgg_code','date','observed'],validate='one_to_one')
        rows=[]
        for code,region in joined.groupby('sgg_code',sort=True):
            train=signals.loc[signals.sgg_code.eq(code)&signals.date.dt.year.le(year-2)]
            for field,(label,availability) in SIGNALS.items():
                good=train[field].dropna()
                threshold=float(good.quantile(.9)) if len(good)>=365 else np.nan
                thresholds.append(dict(region=code,test_year=int(year),signal=field,threshold_p90=threshold,training_days=len(good)))
                values=region.loc[region[field].notna()].copy()
                values['flag']=values[field].gt(threshold) if pd.notna(threshold) else np.nan
                values['signal']=field;values['signal_label']=label;values['availability']=availability
                values['large_error']=(values.observed-values.baseline).abs().gt(values.old_radius)
                rows.append(values[['sgg_code','date','signal','signal_label','availability','flag','large_error']])
        data=pd.concat(rows,ignore_index=True)
        for (signal,label,availability,large),group in data.groupby(['signal','signal_label','availability','large_error']):
            usable=group.loc[group.flag.notna()]
            tables.append(dict(test_year=int(year),signal=signal,label=label,availability=availability,
                old_large_error=bool(large),valid_region_days=len(usable),flagged_region_days=int(usable.flag.sum()),
                flag_rate=float(usable.flag.mean()) if len(usable) else None))
    return pd.DataFrame(tables),pd.DataFrame(thresholds)


def ablation_table(predictions):
    rows=[]
    for year,local in predictions.groupby('test_year'):
        for name in ('baseline','daily_hgb','momentum_hgb','extended_hgb','extended_hgb_deeper','revision'):
            loss=(local.observed-local[name]).abs().groupby(local.sgg_code).mean()
            rows.append(dict(test_year=int(year),model=name,region_count=len(loss),paired_days=len(local),equal_region_mae=float(loss.mean())))
    return pd.DataFrame(rows)
