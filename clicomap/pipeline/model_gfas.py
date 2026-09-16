"""Predeclared GFAS ablation against v4; no automatic deployment or fresh-test reuse.

Run only after all 96 months are verified. Development: 2023/2024. Benchmark:
already-inspected 2025, retained in full including unavailable GFAS dates. GFAS
missingness falls back to the matching v4 predictions, never zero emissions.
"""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .common import DATA, PROCESSED, ROOT, fingerprint, write_frame, write_json, validate_keys
from . import gfas_features as gf
from .baseline_validation import geographic_block
from .model_improvement import CRITERIA, assess, evaluation_frame, fit_candidate, predict, subset_train, paired_week_bootstrap
from .model_refinement import rank_key
from .model_state import STATE, FIRE

OUT = DATA / 'models/improvement_gfas_v1'
CONTROL = DATA / 'models/improvement_v4'
CANDIDATES = [
    {'name':'gfas_local', 'gfas_columns':[gf.FEATURES[0]]},
    {'name':'gfas_spatial', 'gfas_columns':gf.FEATURES.copy()},
]


def verified_control():
    frozen = gf.read_json(CONTROL / 'freeze.json')
    for name, stamp in frozen['files'].items():
        if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
            raise ValueError('Frozen v4 artifact changed: '+name)
    return frozen


def require_ready():
    status_path = gf.OUT / 'build_status.json'
    if not status_path.exists():
        raise ValueError('GFAS features not staged; run gfas_features first')
    status = gf.read_json(status_path)
    if (status.get('training_ready') is not True or status.get('staged_months') != 96
            or len(status.get('months',[])) != 96 or status.get('pending')):
        raise ValueError(f"GFAS not training-ready ({status.get('staged_months',0)}/96 months); fitting refused")
    if fingerprint(gf.OUT / 'gfas_historic_lagged.parquet')['sha256'] != status['output']['sha256']:
        raise ValueError('Feature output changed')
    for month in status['months']:
        for stamp in [month['output'], *[v for v in month['lineage'].values() if isinstance(v,dict) and 'sha256' in v]]:
            if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
                raise ValueError('GFAS feature lineage changed')
    return status


def select_columns(frame, config):
    keep = set(config['gfas_columns']) | {'gfas_source_present_lag2'}
    return frame.drop(columns=[c for c in frame if c.startswith('gfas_') and c not in keep])


def matched_control(path, test):
    control = pd.read_parquet(path)
    validate_keys(control)
    aligned = test[['sgg_code','date','pm25']].merge(control[['sgg_code','date','pm25','prediction']],
        on=['sgg_code','date'], how='left', validate='one_to_one', suffixes=('','_control'))
    if len(control) != len(test) or not np.isfinite(aligned.prediction).all():
        raise ValueError('Control/test population differs')
    np.testing.assert_array_equal(aligned.pm25, aligned.pm25_control)
    return aligned.prediction.to_numpy()


def apply_fallback(raw, frame, required, control):
    present = frame.gfas_source_present_lag2.eq(1).to_numpy()
    use = present & np.isfinite(frame[required]).all(axis=1).to_numpy()
    raw, control = np.asarray(raw), np.asarray(control)
    if raw.shape != use.shape or control.shape != use.shape or not np.isfinite(control).all():
        raise ValueError('Fallback predictions have invalid coverage')
    # A model failure is not a missing-feature case: preserve NaN for assessment.
    return np.where(use, raw, control), use


def fit_fold(config, train, test, control_path, output, criteria):
    control = matched_control(control_path, test)
    model = fit_candidate(train, config)
    prediction, used = apply_fallback(predict(model,test), test, config['gfas_columns'], control)
    scored = evaluation_frame(train, test, prediction)
    scored['v4_prediction'] = control
    scored['gfas_used'] = used
    write_frame(output, scored)
    report = assess(scored, criteria)
    report['fallback_rows'] = int((~used).sum())
    report['gfas_rows'] = int(used.sum())
    report['rmse_difference_vs_v4_95pct_ci'] = paired_week_bootstrap(scored, 'v4_prediction')
    from .model import scores
    report['v4_same_rows'] = scores(scored.pm25, scored.v4_prediction)
    if used.any():
        report['common_gfas_support'] = {'n':int(used.sum()),
            'candidate':scores(scored.loc[used,'pm25'],scored.loc[used,'prediction']),
            'v4':scores(scored.loc[used,'pm25'],scored.loc[used,'v4_prediction'])}
    print(json.dumps({'candidate':config['name'], 'overall':report['overall'],
                      'fallback_rows':report['fallback_rows'], 'failures':report['failures']}),flush=True)
    return model, scored, report


def develop():
    # All checks precede creating an experiment or reading benchmark scores.
    status = require_ready()
    control_freeze = verified_control()
    if OUT.exists():
        raise ValueError('GFAS experiment already exists; never overwrite an attempted experiment')
    criteria = gf.read_json(CRITERIA)
    cache_path = PROCESSED / 'model_improvement/historic_features.parquet'
    cache_meta = gf.read_json(cache_path.with_suffix('.json'))
    for stamp in cache_meta.values():
        if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
            raise ValueError('Base-feature cache lineage changed')
    # Use the same trusted base inputs as v4; no fresh 2026 outcome file is read.
    frame = pd.read_parquet(cache_path)
    for path in (STATE, FIRE, gf.OUT / 'gfas_historic_lagged.parquet'):
        frame = frame.merge(pd.read_parquet(path), on=['sgg_code','date'],how='left',validate='one_to_one')
    configs = [{**control_freeze['selected'], **c} for c in CANDIDATES]
    control_paths = {year:CONTROL / f"{control_freeze['selected']['name']}_{year}_predictions.parquet" for year in [2023,2024]}
    protocol = {'created_at':pd.Timestamp.now(tz='UTC').isoformat(), 'candidates':configs,
        'criteria':fingerprint(CRITERIA), 'control_freeze':fingerprint(CONTROL / 'freeze.json'),
        'control_predictions':{str(y):fingerprint(p) for y,p in control_paths.items()},
        'feature_status':fingerprint(gf.OUT / 'build_status.json'), 'base_features':fingerprint(cache_path),
        'code':fingerprint(__file__), 'selection':'Failed fixed 2023/2024 gates first, mean RMSE second; v4 wins exact ties',
        'fallback':'If any required GFAS feature is missing, use matching v4 fold prediction; all eligible test rows retained',
        'scope':'Weather-conditioned retrospective hindcast; distance proxies are not physical smoke transport',
        'no_new_independent_test':True, 'previous_2025_and_2026_results_already_known':True,
        'no_2025_scores_in_selection':True, 'fresh_2026_not_read_in_this_experiment':True}
    write_json(OUT / 'candidate_protocol.json', protocol)
    control_folds = []
    for year,path in control_paths.items():
        control_folds.append({'year':year,'report':assess(pd.read_parquet(path),criteria)})
    experiments = [{'config':{**control_freeze['selected'],'name':'v4_control','gfas_columns':[]}, 'folds':control_folds}]
    for config in configs:
        use = select_columns(frame, config)
        folds = []
        for year in [2023,2024]:
            train = subset_train(use,year,config)
            test = use.loc[use.training_eligible & use.date.dt.year.eq(year)].copy()
            _,_,report = fit_fold(config,train,test,control_paths[year],OUT / f'{config["name"]}_{year}_predictions.parquet',criteria)
            folds.append({'year':year,'report':report})
        experiments.append({'config':config,'folds':folds})
        write_json(OUT / 'development.json',experiments)
    selected = min(experiments,key=rank_key)
    config = selected['config']
    # This marker is written before reused 2025 scores are computed.
    write_json(OUT / 'selection.json',{'selected':config,'rank':rank_key(selected),
        'created_at':pd.Timestamp.now(tz='UTC').isoformat(),'policy_effect_validated':False,
        'deployment_approved':False,'selection_years':[2023,2024]})
    if not config['gfas_columns']:
        write_json(OUT / 'result.json',{'selected':'v4_control','gfas_promoted':False,
            'reason':'Neither GFAS candidate outranked v4 on fixed development criteria',
            'full_acceptance':False,'model_updated':False,'new_independent_test':False})
        return
    use = select_columns(frame,config)
    train = subset_train(use,2025,config)
    test = use.loc[use.training_eligible & use.date.dt.year.eq(2025)].copy()
    benchmark,scored,report = fit_fold(config,train,test,CONTROL / 'benchmark_2025_predictions.parquet',
        OUT / 'benchmark_2025_predictions.parquet',criteria)
    report['role'] = 'Already-inspected 2025 diagnostic; NOT independent confirmation'
    write_json(OUT / 'benchmark_2025.json',report)
    joblib.dump(benchmark,OUT / 'benchmark_model_2025.joblib',compress=3)
    # Fixed previously diagnosed extreme-fire window: retain all districts/rows.
    event = scored.loc[scored.date.between('2025-03-22','2025-03-31')].copy()
    event['absolute_error'] = (event.prediction-event.pm25).abs()
    write_frame(OUT / 'fire_window_2025_predictions.parquet',event)
    from .model import scores
    write_json(OUT / 'fire_window_2025.json',{'role':'Previously inspected event diagnostic, not a selection set',
        'n':len(event),'candidate':scores(event.pm25,event.prediction),'v4':scores(event.pm25,event.v4_prediction),
        'largest_errors':event.nlargest(20,'absolute_error')[['sgg_code','date','pm25','prediction','v4_prediction','gfas_used','absolute_error']]
            .assign(date=lambda x:x.date.dt.strftime('%Y-%m-%d')).to_dict('records')})
    tr,te,block = geographic_block(train,test,sorted(use.sgg_code.unique()),pd.read_parquet(PROCESSED / 'spatial_edges.parquet'))
    _,_,spatial = fit_fold(config,tr,te,CONTROL / 'spatial_2025_predictions.parquet',OUT / 'spatial_2025_predictions.parquet',criteria)
    spatial.update(block=block, interpretation='Parameter transfer WITH held-district historical PM/gases; NOT ungauged/cold-start')
    write_json(OUT / 'spatial_2025.json',spatial)
    final_train = subset_train(use,2026,config)
    final = fit_candidate(final_train,config)
    joblib.dump(final,OUT / 'model.joblib',compress=3)
    restored = joblib.load(OUT / 'model.joblib')
    np.testing.assert_array_equal(predict(final,final_train.tail(1000)),predict(restored,final_train.tail(1000)))
    verified_control()
    write_json(OUT / 'freeze.json',{'selected':config,'model':fingerprint(OUT / 'model.joblib'),
        'protocol':fingerprint(OUT / 'candidate_protocol.json'),'features':status['output'],
        'criteria':fingerprint(CRITERIA),'code':fingerprint(__file__),
        'fallback_model':control_freeze['files']['model'],'roundtrip_exact':True,
        'feature_columns':final['columns'],'operational_forecast_validated':False,
        'policy_effect_validated':False,'deployment_approved':False,'full_acceptance':False,
        'new_independent_test':False,'ui_updated':False,
        'note':'Research artifact requires apply_fallback with matching trusted v4 model; not a standalone deployed predictor'})
    write_json(OUT / 'result.json',{'selected':config['name'],'gfas_promoted':False,
        'reason':'Development-selected research candidate only; independent and operational validation still missing',
        'full_acceptance':False,'model_updated':True,'ui_updated':False,'new_independent_test':False})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action',choices=['prepare','develop'])
    action = parser.parse_args().action
    if action == 'prepare':
        print(json.dumps(gf.build()),flush=True)
    else:
        develop()
