"""Reviewed Poisson structure and local regularized candidates, selected in past."""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from .policy_reliability import Ridge
from .pm_revision import baseline_validation

ALPHAS=(.1,1.,10.,100.)
EXTRA_MODELS=('local_ridge','pooled_poisson','late_persistence')


def add_geographic_categories(frame):
    result=frame.copy(deep=True)
    regions=sorted(result.sgg_code.unique());provinces=sorted({code[:2] for code in regions})
    result['region_id']=result.sgg_code.map({code:i for i,code in enumerate(regions)})
    result['province_id']=result.sgg_code.str[:2].map({code:i for i,code in enumerate(provinces)})
    return result,dict(regions=regions,provinces=provinces)


def pooled_poisson(frame,columns,fit,query):
    """Architecture from the archived v4 study; no random early-stop split."""
    train=frame.loc[fit]
    if not np.isfinite(train.observed).all() or train.observed.lt(0).any():
        raise ValueError('Finite nonnegative training targets required')
    count=train.groupby('sgg_code')['sgg_code'].transform('size')
    weights=1/count.to_numpy();weights=weights*len(train)/weights.sum()
    model=HistGradientBoostingRegressor(loss='poisson',learning_rate=.07,max_iter=220,
        max_leaf_nodes=31,min_samples_leaf=80,l2_regularization=5.,
        categorical_features=['region_id','province_id'],early_stopping=False,random_state=1926)
    model.fit(train[columns],train.observed,sample_weight=weights)
    predicted=model.predict(frame.loc[query,columns])
    if not np.isfinite(predicted).all() or (predicted<0).any():
        raise ValueError('Invalid Poisson prediction')
    return predicted,model


def old_validation_calibration(local,masks,old_selection):
    query=masks['select']|masks['calibrate']
    result=local.loc[query,['date','observed','pm_lag_1','state_pm_late6_lag1']].copy()
    if old_selection['model']=='persistence':
        result['baseline']=result.pm_lag_1
        return result
    columns=baseline_validation(local,old_selection)
    model=Ridge.fit(local.loc[masks['fit'],columns],local.loc[masks['fit'],'observed'],old_selection['alpha'])
    result['baseline']=np.maximum(0.,model.predict(local.loc[query,columns]))
    refit=masks['fit']|masks['select']
    model=Ridge.fit(local.loc[refit,columns],local.loc[refit,'observed'],old_selection['alpha'])
    result.loc[local.index[masks['calibrate']],'baseline']=np.maximum(0.,model.predict(local.loc[masks['calibrate'],columns]))
    return result


def regional_ridge(local,columns,masks):
    val=masks['select'];trials=[]
    for alpha in ALPHAS:
        model=Ridge.fit(local.loc[masks['fit'],columns],local.loc[masks['fit'],'observed'],alpha)
        point=np.maximum(0.,model.predict(local.loc[val,columns]))
        trials.append(dict(alpha=alpha,mae=float(np.mean(np.abs(local.loc[val,'observed'].to_numpy()-point)))))
    best=min(trials,key=lambda row:(row['mae'],row['alpha']))
    model=Ridge.fit(local.loc[masks['fit']|val,columns],local.loc[masks['fit']|val,'observed'],best['alpha'])
    query=masks['calibrate']|masks['test']
    return np.maximum(0.,model.predict(local.loc[query,columns])),best,trials
