"""Release-aware chronological CQR calibration; no operational availability claim."""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from . import model_transport_intervals as mc
from .common import DATA, ROOT, fingerprint, validate_keys, write_frame, write_json
from .prediction_intervals import corrected_quantile

mr, mt = mc.mr, mc.mt
OUT = DATA / 'models/season_calibration_v1'
PROTOCOL = ROOT / 'examples/season_calibration_protocol_v1.json'
QCOLS = ['q025','q05','q95','q975']
METHODS = ['static','rolling90','rolling180_risk','aci90']


def release_times(dates):
    """Explicit research assumption: available on the following KST day at 18:00."""
    return pd.DatetimeIndex(dates).tz_localize('Asia/Seoul') + pd.Timedelta(days=1,hours=18)


def prediction_rows(bundle, rows, calibration=False):
    x = rows.drop(columns=['pm25'],errors='ignore')
    if calibration:
        with threadpool_limits(limits=4):
            p = bundle['point']['estimator'].predict(x[bundle['point']['columns']])
        # Calibration-bank probabilities never enter correction or ACI state.
        values = {'base':p,'probability':np.zeros(len(x)), 'quantiles':mc.quantiles(bundle,x)}
    else:
        values = mc.predict(bundle,x)
    out = x[['sgg_code','date',*mr.STATE_COLS]].copy()
    out['prediction'], out['high_pm_probability'] = values['base'],values['probability']
    out[QCOLS] = values['quantiles']
    return out


def stream(predictions, outcomes, start, end, method):
    """Emit each day using only released outcomes; record every state transition.

Predictions contain no targets. Outcomes are a separate replay event stream.
One release timestamp per outcome day is required for daily block feedback.
"""
    if method not in METHODS:
        raise ValueError('Unknown prespecified method')
    predictions, outcomes = predictions.copy(), outcomes.copy()
    validate_keys(predictions); validate_keys(outcomes)
    if 'pm25' in predictions:
        raise ValueError('Prediction inputs must not contain outcomes')
    if not isinstance(outcomes.available_at.dtype,pd.DatetimeTZDtype):
        raise ValueError('Outcome release timestamps must have an explicit timezone')
    if outcomes.available_at.isna().any() or outcomes.groupby('date').available_at.nunique().ne(1).any():
        raise ValueError('One known release event per target day required')
    day_end = pd.DatetimeIndex(outcomes.date).tz_localize('Asia/Seoul') + pd.Timedelta(days=1)
    if (outcomes.available_at.to_numpy() < day_end.to_numpy()).any():
        raise ValueError('Full-day outcome cannot be released before the day ends')
    if not np.isfinite(predictions[['prediction',*QCOLS]].to_numpy()).all():
        raise ValueError('Missing forecast; never silently drop requested predictions')
    if (np.diff(predictions[QCOLS].to_numpy(),axis=1)<0).any():
        raise ValueError('Quantiles must be ordered')
    start,end = pd.Timestamp(start),pd.Timestamp(end)
    pred_by_day = {day:rows for day,rows in predictions.groupby('date',sort=True)}
    events = sorted([(g.available_at.iloc[0],d,g) for d,g in outcomes.groupby('date',sort=True)],key=lambda e:(e[0],e[1]))
    alpha = {'90':.1,'95':.05}
    blocks, issued, results, trace = [],{},[],[]
    event_idx, static_pool = 0,None
    for day in pd.date_range(start,end):
        if day not in pred_by_day:
            raise ValueError('Missing requested target date')
        issue = day.tz_localize('Asia/Seoul')-pd.Timedelta(hours=3)
        released = 0
        while event_idx<len(events) and events[event_idx][0]<=issue:
            available_at,event_day,obs = events[event_idx]
            if event_day>=day:
                raise ValueError('Future target event reached issue')
            if event_day in pred_by_day:
                # Filter release events BEFORE touching outcomes or calculating residuals.
                valid = obs.loc[obs.pm25.notna(),['sgg_code','date','pm25']]
                known = pred_by_day[event_day].merge(valid,on=['sgg_code','date'],how='inner',validate='one_to_one')
                if len(known):
                    if not np.isfinite(known.pm25).all() or known.pm25.lt(0).any():
                        raise ValueError('Invalid released outcome')
                    for level,lo,hi in [('90','q05','q95'),('95','q025','q975')]:
                        known['score_'+level] = np.maximum.reduce([known[lo]-known.pm25,known.pm25-known[hi],np.zeros(len(known))])
                    known['risk'] = np.digitize(known.prediction,[15.,35.])
                    known['available_at'] = available_at
                    blocks.append(known[['date','risk','score_90','score_95','available_at']])
                    if method=='aci90' and event_day in issued:
                        previous = issued[event_day].merge(valid,on=['sgg_code','date'],validate='one_to_one')
                        for level in ['90','95']:
                            miss = (~previous.pm25.between(previous['lower_'+level],previous['upper_'+level])).mean()
                            alpha[level] = float(np.clip(alpha[level]+.02*(1-int(level)/100-miss),.002,.25))
                        released += 1
            event_idx += 1
        if not blocks:
            raise ValueError('No released residual history at first issue')
        available = pd.concat(blocks,ignore_index=True)
        if static_pool is None:
            static_pool = available.loc[available.date.lt(start)].copy()
            if static_pool.empty:
                raise ValueError('Need preceding calibration seed')
        window = 180 if method=='rolling180_risk' else 90
        if method=='static':
            pool = static_pool
        else:
            latest = available.date.max()
            pool = available.loc[available.date.ge(latest-pd.Timedelta(days=window-1))]
            if len(pool)<200 or pool.date.nunique()<20:
                pool = available
        today = pred_by_day[day].copy()
        risk = np.digitize(today.prediction,[15.,35.])
        for level,lo,hi in [('90','q05','q95'),('95','q025','q975')]:
            correction = np.full(len(today),corrected_quantile(pool['score_'+level],1-alpha[level]))
            if method=='rolling180_risk':
                for group in np.unique(risk):
                    group_pool = pool.loc[pool.risk.eq(group)]
                    if len(group_pool)>=200 and group_pool.date.nunique()>=20:
                        correction[risk==group] = corrected_quantile(group_pool['score_'+level],1-alpha[level])
            today['lower_'+level] = np.maximum(0,today[lo]-correction)
            today['upper_'+level] = today[hi]+correction
        today['lower_95'] = np.minimum(today.lower_95,today.lower_90)
        today['upper_95'] = np.maximum(today.upper_95,today.upper_90)
        today['status'] = 'research_release_assumption'
        today['missing_history_features'] = today[mr.STATE_COLS].isna().sum(axis=1)
        issued[day] = today[['sgg_code','date','lower_90','upper_90','lower_95','upper_95']]
        results.append(today)
        trace.append({'date':str(day.date()),'issue_at':issue.isoformat(),'pool_n':len(pool),'pool_days':pool.date.nunique(),
            'latest_used_outcome_date':str(pool.date.max().date()),'latest_release_used':pool.available_at.max().isoformat(),
            'alpha90':alpha['90'],'alpha95':alpha['95'],'feedback_days_released':released,
            'availability_verified':False})
    return pd.concat(results,ignore_index=True),trace


def report(rows):
    observed = rows.loc[rows.pm25.notna()]
    result = mr.report(observed)
    result.update(requested_rows=len(rows),unobserved_rows=int(rows.pm25.isna().sum()),
        coverage95_week_bootstrap=mr.week_coverage_interval(observed,'95'))
    result['months'] = {str(month):mr.interval_metrics(g,'95') for month,g in observed.groupby(observed.date.dt.month)}
    result['regions'] = {str(code):mr.interval_metrics(g,'95') for code,g in observed.groupby('sgg_code')}
    return result


def choose(folds):
    eligible = []
    def mean(name,*path):
        vals=[]
        for fold in folds.values():
            v=fold[name]
            for key in path:
                v=v[key]
            vals.append(v)
        return float(np.mean(vals))
    for name in METHODS[1:]:
        ok = mean(name,'intervals','95','overall','mean_width')<=1.15*mean('static','intervals','95','overall','mean_width')
        ok &= mean(name,'intervals','95','overall','mean_interval_score')<=mean('static','intervals','95','overall','mean_interval_score')
        for fold in folds.values():
            ni,si = fold[name]['intervals']['95'],fold['static']['intervals']['95']
            ok &= ni['overall']['coverage']>=.94
            ok &= ni['high_pm']['coverage']>=si['high_pm']['coverage']-.01
            for s in si['seasons']:
                ok &= ni['seasons'][s]['coverage']>=max(.90,si['seasons'][s]['coverage']-.01)
        if ok:
            eligible.append(name)
    return {'selected':min(eligible,key=lambda n:(mean(n,'intervals','95','overall','mean_interval_score'),mean(n,'intervals','95','overall','mean_width'))) if eligible else 'static',
        'eligible':eligible,'operational_forecast_validated':False}


def verify_prior():
    freeze = json.loads((mc.OUT/'freeze.json').read_text(encoding='utf-8'))
    protocol = json.loads((mc.OUT/'protocol.json').read_text(encoding='utf-8'))
    for stamp in [*freeze['files'].values(),*protocol['sources'].values()]:
        if fingerprint(ROOT/stamp['source_file'])['sha256']!=stamp['sha256']:
            raise ValueError('Previous frozen inputs changed')


def fold(data,year):
    bundle = joblib.load(mc.OUT/f'model_{year}.joblib')
    cal = data.loc[data.date.dt.year.eq(year-1)]
    test = data.loc[data.date.dt.year.eq(year)]
    predictions = pd.concat([prediction_rows(bundle,cal,True),prediction_rows(bundle,test)],ignore_index=True)
    outcomes = pd.concat([cal,test])[['sgg_code','date','pm25']].copy()
    outcomes['available_at'] = release_times(outcomes.date)
    write_frame(OUT/f'inputs_{year}.parquet',predictions)
    write_frame(OUT/f'outcomes_{year}.parquet',outcomes)
    reports={}
    for method in METHODS:
        print(f'Chronological correction {method}, {year}',flush=True)
        rows,trace=stream(predictions,outcomes,f'{year}-01-01',f'{year}-12-31',method)
        rows=rows.merge(test[['sgg_code','date','pm25']],on=['sgg_code','date'],validate='one_to_one')
        write_frame(OUT/f'{method}_{year}.parquet',rows)
        write_json(OUT/f'{method}_{year}.trace.json',trace)
        reports[method]=report(rows)
        q=reports[method]['intervals']['95']
        print(json.dumps({'year':year,'method':method,'coverage95':q['overall']['coverage'],'width95':q['overall']['mean_width'],
            'worst_season':min(v['coverage'] for v in q['seasons'].values()),'high95':q['high_pm']['coverage']}),flush=True)
    write_json(OUT/f'results_{year}.json',reports)
    return reports


def fit_2026(data):
    train = data.loc[data.date.dt.year.le(2024)&data.pm25.notna()]
    cal = data.loc[data.date.dt.year.eq(2025)]
    cols=[*mr.COLUMNS,'cams_pm25_forecast']
    point={'columns':cols,'train_end':str(train.date.max().date()),'probability_calibration_end':'2025-12-30'}
    with threadpool_limits(limits=4):
        print('Fit frozen 2026 CAMS point model on 2018..2024',flush=True)
        point['estimator']=mr.estimator(loss='poisson').fit(train[cols],train.pm25)
        pcal=cal.loc[cal.date.le('2025-12-30')&cal.pm25.notna()]
        cp=point['estimator'].predict(pcal[cols])
        point['probability']=LogisticRegression(C=1.,random_state=1926).fit(cp.reshape(-1,1),pcal.pm25.ge(35))
        bundle={'point':point,'quantiles':{}}
        for q in mr.QUANTILES:
            print(f'Fit frozen 2026 quantile {q}',flush=True)
            bundle['quantiles'][q]=mr.estimator(loss='quantile',quantile=q).fit(train[cols],train.pm25)
    joblib.dump(bundle,OUT/'model_2026.joblib',compress=3)
    seed=prediction_rows(bundle,cal,True)
    write_frame(OUT/'seed_predictions_2025.parquet',seed)
    outcomes=cal[['sgg_code','date','pm25']].copy()
    outcomes['available_at']=release_times(outcomes.date)
    write_frame(OUT/'seed_outcomes_2025.parquet',outcomes)


def run():
    if OUT.exists():
        raise FileExistsError('Preserve attempted seasonal calibration experiments')
    verify_prior()
    data=mt.load_frame()
    write_json(OUT/'protocol.json',{'rules':json.loads(PROTOCOL.read_text(encoding='utf-8')),
        'sources':{n:fingerprint(p) for n,p in [('contract',PROTOCOL),('code',Path(__file__)),('previous_freeze',mc.OUT/'freeze.json')]}})
    development={str(y):fold(data,y) for y in [2023,2024]}
    selection=choose(development)
    write_json(OUT/'selection_before_2025.json',selection)
    diagnostic=fold(data,2025)
    fit_2026(data)
    write_json(OUT/'result.json',{'selection':selection,'2025':diagnostic,'new_season_evaluated':False,
        'ready_for_new_season_sources':True,'operational_forecast_validated':False,'deployment_approved':False})
    write_json(OUT/'freeze_before_new_season.json',{'files':{p.name:fingerprint(p) for p in OUT.iterdir() if p.is_file()},
        'selection':selection,'test_start':'2026-03-01','test_end':'2026-05-31','new_season_targets_read':False,
        'scope':'Frozen rule and model, subsequent state updates permitted only after assumed release', 'deployment_approved':False})


if __name__=='__main__':
    run()
