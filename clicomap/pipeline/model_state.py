"""Iteration 4: prior-evening state and lagged gases, with/without fire proxies.

Only development years select features; freeze precedes first-access fresh test.
Older artifacts are retained as experiments, not silently overwritten/deployed.
"""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .common import DATA, PROCESSED, ROOT, fingerprint, write_frame, write_json
from .improvement_features import IMPROVED, RAW_NEW, build_features, fresh_panel
from .intraday_features import build_fresh
from .baseline_validation import geographic_block
from .model_improvement import (CRITERIA, assess, evaluation_frame, fit_candidate,
                               historic_features, predict, subset_train)
from .model_refinement import rank_key
from .nonnegative_boosting import NonnegativeSquaredBoosting
from threadpoolctl import threadpool_limits
from .model_improvement import columns_for

OUT = DATA / 'models/improvement_v4'
STATE = IMPROVED / 'intraday_historic_lagged.parquet'
FIRE = IMPROVED / 'firms_harmonized_sgg_lagged.parquet'


def add_state(frame, state):
    return frame.merge(state,on=['sgg_code','date'],how='left',validate='one_to_one')


def configured_frame(frame, config):
    if config.get('state') == 'none':
        frame = frame.drop(columns=[c for c in frame if c.startswith('state_')])
    elif config.get('state') == 'pm':
        frame = frame.drop(columns=[c for c in frame if c.startswith(('state_no2','state_co','state_o3'))])
    if not config.get('fire'):
        frame = frame.drop(columns=[c for c in frame if c.startswith('fire_')])
    return frame


def fit_and_score(frame, config, year, criteria, path):
    train = subset_train(frame,year,config)
    test = frame.loc[frame.training_eligible & frame.date.dt.year.eq(year)].copy()
    model = fit_state_candidate(train,config)
    scored = evaluation_frame(train,test,predict(model,test))
    write_frame(path,scored)
    report = assess(scored,criteria)
    report.update(projection_report(model,test))
    print(json.dumps({'candidate':config['name'],'year':year,'overall':report['overall'],
                      'high_pm':report['high_pm'],'failures':report['failures']}),flush=True)
    return model,report,train,test


def fit_state_candidate(train,config):
    if config.get('loss') != 'squared_error':
        return fit_candidate(train,config)
    if train.date.nunique() < 365 or not np.isfinite(train.pm25).all() or train.pm25.lt(0).any():
        raise ValueError('Invalid training observations')
    columns = columns_for(train,config)
    model = NonnegativeSquaredBoosting(loss='squared_error',learning_rate=.07,
        max_iter=220,max_leaf_nodes=31,min_samples_leaf=80,l2_regularization=5,
        early_stopping=False,categorical_features=['region_id','province_id'],random_state=1926)
    with threadpool_limits(limits=4):
        model.fit(train[columns],train.pm25)
    return {'estimator':model,'columns':columns,'config':config,'train_end':str(train.date.max().date()),
            'train_rows':len(train),'policy_effect_validated':False,'operational_forecast_validated':False,
            'postprocessing':'max(raw_prediction,0), specified before fitting'}


def projection_report(model,rows):
    if not hasattr(model['estimator'],'predict_raw'):
        return {'prediction_transform':'Poisson log link; no clipping','raw_negative_predictions':0}
    with threadpool_limits(limits=4):
        raw = model['estimator'].predict_raw(rows[model['columns']])
    return {'prediction_transform':'Squared-error model with explicit nonnegative projection',
            'raw_negative_predictions':int((raw < 0).sum()),'raw_prediction_min':float(raw.min())}


def develop():
    if (OUT / 'freeze.json').exists():
        raise ValueError('Experiment already frozen')
    criteria = json.loads(CRITERIA.read_text())
    base = {'lags':True,'years':6,'max_iter':220,'max_leaf_nodes':31}
    configs = [{**base,'name':'evening_pm','state':'pm','fire':False},
               {**base,'name':'evening_pm_gases','state':'all','fire':False},
               {**base,'name':'evening_pm_gases_fire','state':'all','fire':True},
               {**base,'name':'evening_pm_gases_squared','state':'all','fire':False,'loss':'squared_error'}]
    experiments = json.loads((DATA / 'models/improvement_v1/development.json').read_text())
    experiments = [e for e in experiments if e['config']['name'] == 'lag_poisson']
    for e in experiments:
        e['config'].update(state='none',fire=False)
    write_json(OUT / 'candidate_protocol.json',{'created_at':pd.Timestamp.now(tz='UTC').isoformat(),
        'criteria':fingerprint(CRITERIA),'state':fingerprint(STATE),'fire':fingerprint(FIRE),
        'candidates':configs,'control':'lag_poisson development folds from iteration 1',
        'selection':'Failed fixed development gates first, mean RMSE second',
        'new_data':'Historical hourly late/early PM, max PM, NO2/CO/O3 daily means, all lagged by one KST day',
        'rejected_iteration':'High-PM loss weights did not consistently improve development; not promoted',
        'test_2025_reused':True,'fresh_2026_not_accessed':True})
    frame = add_state(historic_features(),pd.read_parquet(STATE)).merge(pd.read_parquet(FIRE),
        on=['sgg_code','date'],how='left',validate='one_to_one')
    for config in configs:
        use = configured_frame(frame,config)
        folds = []
        for year in [2023,2024]:
            _,report,_,_ = fit_and_score(use,config,year,criteria,OUT / f'{config["name"]}_{year}_predictions.parquet')
            folds.append({'year':year,'report':report})
        experiments.append({'config':config,'folds':folds})
        write_json(OUT / 'development.json',experiments)
    chosen = min(experiments,key=rank_key)
    config = chosen['config']
    use = configured_frame(frame,config)
    train = subset_train(use,2026,config)
    model = fit_state_candidate(train,config)
    joblib.dump(model,OUT / 'model.joblib',compress=3)
    np.testing.assert_array_equal(predict(model,train.tail(1000)),predict(joblib.load(OUT / 'model.joblib'),train.tail(1000)))
    files = {'model':OUT / 'model.joblib','criteria':CRITERIA,'state':STATE,'fire':FIRE,
             'boundary':DATA / 'static/sgg.geojson','state_quality':IMPROVED / 'intraday_quality.json',
             'fire_quality':IMPROVED / 'firms_harmonized_quality.json',
             'historical_panel':PROCESSED / 'model_panel.parquet',
             **{p.stem:p for p in [Path(__file__),Path(__file__).with_name('improvement_features.py'),
                Path(__file__).with_name('intraday_features.py'),Path(__file__).with_name('firms_features.py'),
                Path(__file__).with_name('model_improvement.py'),Path(__file__).with_name('model_refinement.py'),
                Path(__file__).with_name('nonnegative_boosting.py')]}}
    write_json(OUT / 'freeze.json',{'created_at':pd.Timestamp.now(tz='UTC').isoformat(),
        'selected':config,'files':{k:fingerprint(p) for k,p in files.items()},
        'development_all_gates_pass':rank_key(chosen)[0] == 0,'train_end':model['train_end'],
        'feature_columns':model['columns'],'roundtrip_exact':True,'fresh_target_used_for_selection':False,
        'policy_effect_validated':False,'operational_forecast_validated':False,'deployment_approved':False})
    model,report,train,test = fit_and_score(use,config,2025,criteria,OUT / 'benchmark_2025_predictions.parquet')
    report['role'] = 'Reused 2025 benchmark, NOT independent confirmation'
    write_json(OUT / 'benchmark_2025.json',report)
    joblib.dump(model,OUT / 'benchmark_model_2025.joblib',compress=3)
    tr,te,block = geographic_block(train,test,sorted(use.sgg_code.unique()),pd.read_parquet(PROCESSED / 'spatial_edges.parquet'))
    fitted = fit_state_candidate(tr,config)
    scored = evaluation_frame(tr,te,predict(fitted,te))
    report = assess(scored,criteria)
    report.update(projection_report(fitted,te))
    report['block'] = block
    report['interpretation'] = 'Geographic parameter transfer WITH prior PM/gases in held-out districts; not ungauged/cold-start validation'
    write_frame(OUT / 'spatial_2025_predictions.parquet',scored)
    write_json(OUT / 'spatial_2025.json',report)
    print(json.dumps({'selected':config,'spatial':report['overall'],'failures':report['failures']}),flush=True)


def evaluate_fresh():
    if any((d / 'fresh_evaluation_started.json').exists() for d in (DATA / 'models').glob('improvement_v*')):
        raise ValueError('Fresh outcomes already accessed; cannot reuse untouched-test label')
    frozen = json.loads((OUT / 'freeze.json').read_text())
    for name,saved in frozen['files'].items():
        if fingerprint(ROOT / saved['source_file'])['sha256'] != saved['sha256']:
            raise ValueError(f'Frozen artifact changed: {name}')
    csvs = list((PROCESSED / 'era5_validation_2026').glob('era5_sgg_daily_kst_2026-01_2026-02.csv'))
    if len(csvs) != 1:
        raise ValueError('Fresh ERA5 not ready')
    write_json(OUT / 'fresh_evaluation_started.json',{'at':pd.Timestamp.now(tz='UTC').isoformat(),
        'freeze':fingerprint(OUT / 'freeze.json'),'pm_archive':fingerprint(RAW_NEW / 'airkorea_2026.zip'),
        'weather':fingerprint(csvs[0])})
    fresh = fresh_panel()
    original = pd.read_parquet(PROCESSED / 'model_panel.parquet')
    tail = original.loc[original.date.ge(fresh.date.min() - pd.Timedelta(days=7))]
    features = build_features(pd.concat([tail,fresh],ignore_index=True))
    state = pd.concat([pd.read_parquet(STATE),build_fresh()],ignore_index=True)
    features = add_state(features,state).merge(pd.read_parquet(FIRE),on=['sgg_code','date'],how='left',validate='one_to_one')
    features = configured_frame(features,frozen['selected'])
    test = features.loc[features.training_eligible & features.date.dt.year.eq(2026)].copy()
    train = subset_train(historic_features(),2026,frozen['selected'])
    model = joblib.load(OUT / 'model.joblib')
    scored = evaluation_frame(train,test,predict(model,test))
    criteria = json.loads(CRITERIA.read_text())
    report = assess(scored,criteria)
    report.update(projection_report(model,test))
    report['criteria']['fresh_min_days'] = report['days'] >= criteria['criteria']['fresh_test_min_days']
    report['full_acceptance'] = all(report['criteria'].values()) and not report['unassessed_seasons']
    report['all_available_criteria_pass'] = all(report['criteria'].values())
    report['failures'] = [k for k,v in report['criteria'].items() if not v]
    report['role'] = 'First-access 2026 holdout after fixed final model freeze'
    report['limitations'] = ['Jan-Feb only: 59 days cannot meet 60-day district criterion',
        'Spring/summer/autumn not independently confirmed', 'AirKorea provisional; ERA5 retrospective',
        'Past station/gas observations assumed available; operational latency unverified',
        'No prediction interval calibration or causal policy effect validation']
    write_frame(OUT / 'fresh_2026_predictions.parquet',scored)
    write_json(OUT / 'fresh_2026.json',report)
    print(json.dumps({'fresh_2026':report['overall'],'high_pm':report['high_pm'],
                      'failures':report['failures'],'full_acceptance':report['full_acceptance']}),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action',choices=['develop','evaluate-fresh'])
    args = parser.parse_args()
    (develop if args.action == 'develop' else evaluate_fresh)()
