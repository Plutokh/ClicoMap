"""Third bounded iteration: modest high-PM training weights, unchanged test scores.

All evaluation rows keep equal weight. Training labels alone set sample weights.
The weighted objective is explicitly not an unweighted conditional-mean estimator.
"""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from .common import DATA, PROCESSED, ROOT, fingerprint, write_frame, write_json
from .improvement_features import RAW_NEW, build_features, fresh_panel
from .baseline_validation import geographic_block
from .model_improvement import (CRITERIA, assess, columns_for, evaluation_frame,
                               historic_features, predict, subset_train)
from .model_refinement import rank_key

OUT = DATA / 'models/improvement_v3'


def fit(train, config):
    if train.date.nunique() < 365 or not np.isfinite(train.pm25).all() or train.pm25.lt(0).any():
        raise ValueError('Need at least one year of finite nonnegative real training labels')
    columns = columns_for(train,config)
    model = HistGradientBoostingRegressor(loss='poisson',learning_rate=.07,
        max_iter=220,max_leaf_nodes=31,min_samples_leaf=80,l2_regularization=5,
        early_stopping=False,categorical_features=['region_id','province_id'],random_state=1926)
    weights = np.where(train.pm25.ge(35),config['high_pm_weight'],1.)
    with threadpool_limits(limits=4):
        model.fit(train[columns],train.pm25,sample_weight=weights)
    return {'estimator':model,'columns':columns,'config':config,
        'train_end':str(train.date.max().date()),'train_rows':len(train),
        'policy_effect_validated':False,'operational_forecast_validated':False,
        'training_objective':'Poisson deviance weighted for PM>=35; evaluation is unweighted'}


def develop():
    if (OUT / 'freeze.json').exists():
        raise ValueError('Experiment is already frozen')
    criteria = json.loads(CRITERIA.read_text())
    configs = [{'name':f'lag_poisson_weight_{w}', 'lags':True,'fire':False,'years':6,
                'high_pm_weight':w} for w in [1.15,1.30]]
    write_json(OUT / 'candidate_protocol.json',{'created_at':pd.Timestamp.now(tz='UTC').isoformat(),
        'criteria':fingerprint(CRITERIA),'candidates':configs,'selection':'Failed development gates first, mean RMSE second',
        'reason':'High-PM underprediction persists in reused 2025; improve training objective, do not relax threshold',
        'holdout_2025_previously_inspected':True,'fresh_2026_not_accessed':True,
        'test_scoring':'Unweighted, includes every eligible high-PM event; no outlier removal'})
    frame = historic_features()
    experiments = []
    for config in configs:
        folds = []
        for year in [2023,2024]:
            train = subset_train(frame,year,config)
            test = frame.loc[frame.training_eligible & frame.date.dt.year.eq(year)].copy()
            model = fit(train,config)
            scored = evaluation_frame(train,test,predict(model,test))
            report = assess(scored,criteria)
            write_frame(OUT / f'{config["name"]}_{year}_predictions.parquet',scored)
            folds.append({'year':year,'report':report})
            print(json.dumps({'candidate':config['name'],'year':year,'overall':report['overall'],
                              'high_pm':report['high_pm'],'failures':report['failures']}),flush=True)
        experiments.append({'config':config,'folds':folds})
        write_json(OUT / 'development.json',experiments)
    chosen = min(experiments,key=rank_key)
    config = chosen['config']
    train = subset_train(frame,2026,config)
    model = fit(train,config)
    joblib.dump(model,OUT / 'model.joblib',compress=3)
    np.testing.assert_array_equal(predict(model,train.tail(1000)),predict(joblib.load(OUT / 'model.joblib'),train.tail(1000)))
    files = {'model':OUT / 'model.joblib','criteria':CRITERIA,
             'historical_panel':PROCESSED / 'model_panel.parquet',
             'feature_code':Path(__file__).with_name('improvement_features.py'),
             'evaluation_code':Path(__file__).with_name('model_improvement.py'),
             'refinement_code':Path(__file__).with_name('model_refinement.py'),
             'weighted_code':Path(__file__)}
    write_json(OUT / 'freeze.json',{'created_at':pd.Timestamp.now(tz='UTC').isoformat(),
        'selected':config,'files':{k:fingerprint(p) for k,p in files.items()},
        'development_all_gates_pass':rank_key(chosen)[0] == 0,'train_end':model['train_end'],
        'feature_columns':model['columns'],'roundtrip_exact':True,'fresh_target_used_for_selection':False,
        'policy_effect_validated':False,'operational_forecast_validated':False,'deployment_approved':False})
    train = subset_train(frame,2025,config)
    test = frame.loc[frame.training_eligible & frame.date.dt.year.eq(2025)].copy()
    model = fit(train,config)
    joblib.dump(model,OUT / 'benchmark_model_2025.joblib',compress=3)
    scored = evaluation_frame(train,test,predict(model,test))
    report = assess(scored,criteria)
    report['role'] = 'Reused 2025 benchmark, not independent'
    write_frame(OUT / 'benchmark_2025_predictions.parquet',scored)
    write_json(OUT / 'benchmark_2025.json',report)
    print(json.dumps({'selected':config,'benchmark_2025':report['overall'],'high_pm':report['high_pm'],
                      'failures':report['failures']}),flush=True)
    tr,te,block = geographic_block(train,test,sorted(frame.sgg_code.unique()),pd.read_parquet(PROCESSED / 'spatial_edges.parquet'))
    model = fit(tr,config)
    scored = evaluation_frame(tr,te,predict(model,te))
    report = assess(scored,criteria)
    report['block'] = block
    report['interpretation'] = 'Geographic transfer WITH historical PM in held-out districts; not ungauged/cold-start validation'
    write_frame(OUT / 'spatial_2025_predictions.parquet',scored)
    write_json(OUT / 'spatial_2025.json',report)
    print(json.dumps({'spatial':report['overall'],'failures':report['failures']}),flush=True)


def evaluate_fresh():
    for directory in (DATA / 'models').glob('improvement_v*'):
        if (directory / 'fresh_evaluation_started.json').exists():
            raise ValueError('Fresh test already accessed; do not reuse as untouched test')
    frozen = json.loads((OUT / 'freeze.json').read_text())
    for name,saved in frozen['files'].items():
        if fingerprint(ROOT / saved['source_file'])['sha256'] != saved['sha256']:
            raise ValueError(f'Frozen source changed: {name}')
    csvs = list((PROCESSED / 'era5_validation_2026').glob('*.csv'))
    if len(csvs) != 1:
        raise ValueError('Fresh ERA5 is not ready')
    write_json(OUT / 'fresh_evaluation_started.json',{'at':pd.Timestamp.now(tz='UTC').isoformat(),
        'freeze':fingerprint(OUT / 'freeze.json'),'pm_archive':fingerprint(RAW_NEW / 'airkorea_2026.zip'),
        'weather':fingerprint(csvs[0])})
    fresh = fresh_panel()
    original = pd.read_parquet(PROCESSED / 'model_panel.parquet')
    tail = original.loc[original.date.ge(fresh.date.min() - pd.Timedelta(days=7))]
    features = build_features(pd.concat([tail,fresh],ignore_index=True))
    test = features.loc[features.training_eligible & features.date.dt.year.eq(2026)].copy()
    train = subset_train(historic_features(),2026,frozen['selected'])
    scored = evaluation_frame(train,test,predict(joblib.load(OUT / 'model.joblib'),test))
    criteria = json.loads(CRITERIA.read_text())
    report = assess(scored,criteria)
    report['criteria']['fresh_min_days'] = report['days'] >= criteria['criteria']['fresh_test_min_days']
    report['full_acceptance'] = all(report['criteria'].values()) and not report['unassessed_seasons']
    report['all_available_criteria_pass'] = all(report['criteria'].values())
    report['failures'] = [k for k,v in report['criteria'].items() if not v]
    report['role'] = 'First-access 2026 evaluation after fixed model freeze; no tuning on these outcomes'
    report['limitations'] = ['Only Jan-Feb 2026, 59 days; cannot meet fixed 60-day district criterion',
        'Independent spring/summer/autumn confirmation unavailable', 'Provisional AirKorea; retrospective ERA5',
        'Training high-PM weights alter the fitted loss, but all scores are unweighted',
        'No validated operational forecast, prediction intervals, or causal policy effects']
    write_frame(OUT / 'fresh_2026_predictions.parquet',scored)
    write_json(OUT / 'fresh_2026.json',report)
    print(json.dumps({'fresh_2026':report['overall'],'high_pm':report['high_pm'],
                      'failures':report['failures'],'full_acceptance':report['full_acceptance']}),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action',choices=['develop','evaluate-fresh'])
    args = parser.parse_args()
    (develop if args.action == 'develop' else evaluate_fresh)()
