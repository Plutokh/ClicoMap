"""Iteration 2: criterion-first development selection and harmonized fire ablation.

Acceptance thresholds remain v1. Ranking changes are explicitly recorded before
the new fits. The fresh test is accessed once only, after freezing this selection.
"""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .common import DATA, PROCESSED, fingerprint, write_frame, write_json
from .baseline_validation import geographic_block
from .improvement_features import IMPROVED, RAW_NEW, build_features, fresh_panel
from .model_improvement import (OUT as V1, CRITERIA, assess, evaluation_frame,
                               fit_candidate, historic_features, predict, subset_train)

OUT = DATA / 'models/improvement_v2'
FIRE = IMPROVED / 'firms_harmonized_sgg_lagged.parquet'


def add_fire(frame):
    return frame.merge(pd.read_parquet(FIRE), on=['sgg_code','date'], how='left', validate='one_to_one')


def rank_key(experiment):
    failures = sum(len(fold['report']['failures']) for fold in experiment['folds'])
    rmse = float(np.mean([fold['report']['overall']['rmse'] for fold in experiment['folds']]))
    return failures, rmse


def develop():
    if (OUT / 'freeze.json').exists():
        raise ValueError('Refinement already frozen; do not overwrite experiment')
    criteria = json.loads(CRITERIA.read_text())
    experiments = json.loads((V1 / 'development.json').read_text())
    experiments = [e for e in experiments if e['config']['lags']]
    for e in experiments:
        e['config']['fire'] = False
        e['role'] = 'Reused development evidence from iteration 1'
    configs = [{**e['config'], 'name':e['config']['name'] + '_fire', 'fire':True} for e in experiments]
    write_json(OUT / 'candidate_protocol.json', {
        'created_at':pd.Timestamp.now(tz='UTC').isoformat(), 'criteria':fingerprint(CRITERIA),
        'candidates':configs, 'selection':'Minimize number of failed fixed development gates; break ties by mean RMSE across 2023/2024',
        'change_from_v1':'V1 pure RMSE ranking selected a model that failed the 2023 high-concentration bias gate. Thresholds unchanged.',
        'no_2025_or_2026_scores_used_for_ranking':True,
        'fire':fingerprint(FIRE), 'reused_development':fingerprint(V1 / 'development.json')})
    plain = historic_features()
    frame = add_fire(plain)
    for config in configs:
        folds = []
        for year in [2023,2024]:
            train = subset_train(frame, year, config)
            test = frame.loc[frame.training_eligible & frame.date.dt.year.eq(year)].copy()
            fitted = fit_candidate(train, config)
            scored = evaluation_frame(train,test,predict(fitted,test))
            report = assess(scored,criteria)
            write_frame(OUT / f'{config["name"]}_{year}_predictions.parquet',scored)
            folds.append({'year':year,'report':report})
            print(json.dumps({'candidate':config['name'],'year':year,'overall':report['overall'],
                              'high_pm':report['high_pm'],'failures':report['failures']}),flush=True)
        experiments.append({'config':config,'folds':folds})
        write_json(OUT / 'development.json', experiments)
    selected = min(experiments,key=rank_key)
    config = selected['config']
    training_frame = frame if config['fire'] else plain
    train = subset_train(training_frame,2026,config)
    fitted = fit_candidate(train,config)
    model_path = OUT / 'model.joblib'
    joblib.dump(fitted,model_path,compress=3)
    np.testing.assert_array_equal(predict(fitted,train.tail(1000)),predict(joblib.load(model_path),train.tail(1000)))
    files = {'model':model_path,'criteria':CRITERIA,'fire':FIRE,
             'historical_panel':PROCESSED / 'model_panel.parquet',
             'feature_code':Path(__file__).with_name('improvement_features.py'),
             'fire_code':Path(__file__).with_name('firms_features.py'),
             'evaluation_code':Path(__file__).with_name('model_improvement.py'),
             'refinement_code':Path(__file__)}
    freeze = {'created_at':pd.Timestamp.now(tz='UTC').isoformat(), 'selected':config,
              'files':{k:fingerprint(p) for k,p in files.items()},
              'development_all_gates_pass':rank_key(selected)[0] == 0,
              'train_end':fitted['train_end'],'feature_columns':fitted['columns'],
              'roundtrip_exact':True,'fresh_target_used_for_selection':False,
              'policy_effect_validated':False,'operational_forecast_validated':False,'deployment_approved':False}
    write_json(OUT / 'freeze.json',freeze)
    train = subset_train(training_frame,2025,config)
    test = training_frame.loc[training_frame.training_eligible & training_frame.date.dt.year.eq(2025)].copy()
    fitted_2025 = fit_candidate(train,config)
    scored = evaluation_frame(train,test,predict(fitted_2025,test))
    report = assess(scored,criteria)
    report['role'] = 'Previously inspected 2025 benchmark, not independent confirmation'
    write_frame(OUT / 'benchmark_2025_predictions.parquet',scored)
    write_json(OUT / 'benchmark_2025.json',report)
    joblib.dump(fitted_2025,OUT / 'benchmark_model_2025.joblib',compress=3)
    print(json.dumps({'selected':config,'benchmark_2025':report['overall'], 'high_pm':report['high_pm'],
                      'failures':report['failures']}),flush=True)
    edges = pd.read_parquet(PROCESSED / 'spatial_edges.parquet')
    tr,te,block = geographic_block(train,test,sorted(plain.sgg_code.unique()),edges)
    spatial_fit = fit_candidate(tr,config)
    spatial_scored = evaluation_frame(tr,te,predict(spatial_fit,te))
    spatial = assess(spatial_scored,criteria)
    spatial['block'] = block
    spatial['interpretation'] = 'Parameter transfer with held-out district past observations available; NOT ungauged/cold-start validation'
    write_frame(OUT / 'spatial_2025_predictions.parquet',spatial_scored)
    write_json(OUT / 'spatial_2025.json',spatial)
    print(json.dumps({'spatial':spatial['overall'],'failures':spatial['failures']}),flush=True)


def evaluate_fresh():
    freeze_path = OUT / 'freeze.json'
    freeze = json.loads(freeze_path.read_text())
    marker = OUT / 'fresh_evaluation_started.json'
    if marker.exists() or (V1 / 'fresh_evaluation_started.json').exists():
        raise ValueError('Fresh outcomes already accessed; independent label cannot be reused')
    from .common import ROOT
    for name, saved in freeze['files'].items():
        if fingerprint(ROOT / saved['source_file'])['sha256'] != saved['sha256']:
            raise ValueError(f'Frozen file changed: {name}')
    # Record raw holdout hashes before outcome normalization.
    csvs = list((PROCESSED / 'era5_validation_2026').glob('*.csv'))
    if len(csvs) != 1:
        raise ValueError('Fresh ERA5 is not ready')
    write_json(marker,{'at':pd.Timestamp.now(tz='UTC').isoformat(),'freeze':fingerprint(freeze_path),
        'pm_archive':fingerprint(RAW_NEW / 'airkorea_2026.zip'),'weather':fingerprint(csvs[0])})
    fresh = fresh_panel()
    historical = pd.read_parquet(PROCESSED / 'model_panel.parquet')
    tail = historical.loc[historical.date.ge(fresh.date.min() - pd.Timedelta(days=7))]
    features = build_features(pd.concat([tail,fresh],ignore_index=True))
    if freeze['selected']['fire']:
        features = add_fire(features)
    test = features.loc[features.training_eligible & features.date.dt.year.eq(2026)].copy()
    fitted = joblib.load(OUT / 'model.joblib')
    train = subset_train(historic_features(),2026,freeze['selected'])
    scored = evaluation_frame(train,test,predict(fitted,test))
    criteria = json.loads(CRITERIA.read_text())
    report = assess(scored,criteria)
    report['criteria']['fresh_min_days'] = report['days'] >= criteria['criteria']['fresh_test_min_days']
    report['full_acceptance'] = all(report['criteria'].values()) and not report['unassessed_seasons']
    report['all_available_criteria_pass'] = all(report['criteria'].values())
    report['failures'] = [k for k,v in report['criteria'].items() if not v]
    report['role'] = 'First-access temporal test after frozen selection; no further tuning uses this as an untouched test'
    report['limitations'] = ['Jan-Feb 2026 only; 59 days do not meet 60-day district gate',
                            'Other seasons not independently validated; AirKorea provisional',
                            'Retrospective weather and finalized past PM, not real-time inputs',
                            'No causal policy sensitivity or forecast uncertainty calibration']
    write_frame(OUT / 'fresh_2026_predictions.parquet',scored)
    write_json(OUT / 'fresh_2026.json',report)
    print(json.dumps({'fresh_2026':report['overall'],'high_pm':report['high_pm'],
                      'failures':report['failures'],'full_acceptance':report['full_acceptance']}),flush=True)


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action',choices=['develop','evaluate-fresh'])
    args = parser.parse_args()
    (develop if args.action == 'develop' else evaluate_fresh)()


if __name__ == '__main__':
    main()
