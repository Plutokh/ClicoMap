"""Past-only residual calibration shared by reference and revised hindcasts."""
from collections import deque
import numpy as np
import pandas as pd
from .v4_revision import _regime, point_metrics, groups


def rolling_calibration(previous, test, point, window_days=365):
    required={'sgg_code','date','pm25','v4',point,'pm_lag1','state_pm_late6_lag1','train_end'}
    for frame in (previous,test):
        if not required<=set(frame):raise ValueError('Calibration inputs incomplete')
        if frame.duplicated(['sgg_code','date']).any():raise ValueError('Duplicate calibration rows')
        if not pd.to_datetime(frame.train_end).lt(frame.date).all():raise ValueError('In-sample residual source')
    if previous.date.max()>=test.date.min():raise ValueError('Calibration must precede query dates')
    history=previous.copy(deep=True);query=test.copy(deep=True)
    for frame in (history,query):
        frame['province']=frame.sgg_code.str[:2];frame['regime']=_regime(frame)
        frame['error']=frame.pm25-frame[point]
    batches=deque([history]);output=[]
    for day,current in query.groupby('date',sort=True):
        cutoff=day-pd.Timedelta(days=window_days)
        while batches and batches[0].date.max()<cutoff:batches.popleft()
        past=pd.concat(batches,ignore_index=True)
        past=past.loc[past.date.ge(cutoff)&past.date.lt(day)&past.error.notna()]
        if past.empty:raise ValueError('No earlier calibration residuals')
        errors=past.error
        q=current.copy();q['calibration_start']=past.date.min();q['calibration_end']=past.date.max()
        q['calibration_group']='national';q['calibration_n']=len(past)
        for name,quantile in [('lo',.05),('median',.5),('hi',.95)]:
            q[name]=errors.quantile(quantile,interpolation='nearest')
        remaining=pd.Series(True,index=q.index)
        for keys,minimum,label in [(['sgg_code','regime'],60,'region_regime'),(['province','regime'],120,'province_regime'),
            (['regime'],200,'national_regime'),(['sgg_code'],60,'region'),(['province'],120,'province')]:
            grouped=past.groupby(keys,dropna=False).error
            table=grouped.quantile([.05,.5,.95],interpolation='nearest').unstack()
            table.columns=['lo','median','hi'];table['n']=grouped.count()
            index=pd.MultiIndex.from_frame(q[keys]) if len(keys)>1 else pd.Index(q[keys[0]])
            aligned=table.reindex(index).set_axis(q.index);valid=remaining&aligned.n.ge(minimum)
            q.loc[valid,['lo','median','hi']]=aligned.loc[valid,['lo','median','hi']]
            q.loc[valid,'calibration_group']=label;q.loc[valid,'calibration_n']=aligned.loc[valid,'n']
            remaining &= ~valid
        regional=past.groupby('sgg_code').error.agg(lambda s:s.abs().quantile(.9,interpolation='higher'))
        radius=q.sgg_code.map(regional).fillna(errors.abs().quantile(.9,interpolation='higher'))
        q['static_lower']=(q[point]-radius).clip(lower=0);q['static_upper']=q[point]+radius
        q['context_lower']=(q[point]+q.lo).clip(lower=0);q['context_upper']=(q[point]+q.hi).clip(lower=0)
        q['adjusted']=(q[point]+q['median']).clip(lower=0)
        output.append(q.drop(columns=['province','regime','error','lo','median','hi']))
        batches.append(current)
    return pd.concat(output,ignore_index=True)


def select_correction(development):
    """Declare point correction using 2024 only; never inspect 2025 labels here."""
    if set(development.test_year.unique())!={2024}:raise ValueError('2024 development only')
    choices=[];reference=point_metrics(development,'v4')
    for model in ['revision','revision_adjusted']:
        metrics=point_metrics(development,model)
        eligible=metrics['mae']<=reference['mae']*1.02 and metrics['rmse']<=reference['rmse']*1.02
        score=sum(weight*point_metrics(development.loc[groups(development)[group]],model)['mae']/
            point_metrics(development.loc[groups(development)[group]],'v4')['mae']
            for group,weight in [('all',.35),('high_35',.35),('abrupt_10',.3)])
        choices.append(dict(model=model,eligible=bool(eligible),development_score=float(score)))
    eligible=[c for c in choices if c['eligible']]
    return (min(eligible,key=lambda c:(c['development_score'],c['model']!='revision'))['model'] if eligible else 'v4'),choices
