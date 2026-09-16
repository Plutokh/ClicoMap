"""Build a separate, frozen point + interval model using historical data only.

Train 2018-2023, calibrate 2024, diagnose already-inspected 2025. Never refit the
point model after calibration. The existing v4 and its 2026 holdout are preserved.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn

from .common import DATA, PROCESSED, ROOT, fingerprint, write_frame, write_json
from .model_improvement import CRITERIA, SEASONS, assess, evaluation_frame, fit_candidate, predict, subset_train
from .prediction_intervals import (LEVELS, SCOPE, add_intervals, calibrate, checked_rows,
                                  interval_metrics, load_bundle, predict_frame, week_coverage_interval)

CONTROL = DATA / 'models/improvement_v4'
OUT = DATA / 'models/prediction_intervals_v1'
CACHE = PROCESSED / 'model_improvement/historic_features.parquet'
STATE = PROCESSED / 'model_improvement/intraday_historic_lagged.parquet'
FIRE = PROCESSED / 'model_improvement/firms_harmonized_sgg_lagged.parquet'


def verified_inputs():
    frozen = json.loads((CONTROL / 'freeze.json').read_text(encoding='utf-8'))
    sources = dict(frozen['files'])
    sources.update(json.loads(CACHE.with_suffix('.json').read_text(encoding='utf-8')))
    for name, stamp in sources.items():
        if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
            raise ValueError('Frozen v4 input changed: ' + name)
    return frozen, sources


def historical_frame(frozen):
    frame = pd.read_parquet(CACHE)
    for path in (STATE, FIRE):
        frame = frame.merge(pd.read_parquet(path), on=['sgg_code', 'date'], how='left', validate='one_to_one')
    # An explicit feature list prevents newly added columns from becoming predictors.
    frame = checked_rows(frame[['sgg_code', 'date', 'pm25', 'training_eligible', *frozen['feature_columns']]])
    if frame.date.min() != pd.Timestamp('2018-01-01') or frame.date.max() != pd.Timestamp('2025-12-31'):
        raise ValueError('This protocol requires historical 2018-2025 inputs only')
    for year in (2024, 2025):
        rows = frame.loc[frame.date.dt.year.eq(year)]
        expected = pd.MultiIndex.from_product([pd.date_range(f'{year}-01-01', f'{year}-12-31'),
                                               sorted(frame.sgg_code.unique())], names=['date', 'sgg_code'])
        actual = pd.MultiIndex.from_frame(rows[['date', 'sgg_code']])
        if len(actual) != len(expected) or len(expected.difference(actual)):
            raise ValueError('Missing district/calendar-day inputs in protocol period')
    return frame


def diagnostics(rows, calibration):
    report = {'role': 'Reused 2025 diagnosis, not independent confirmation', 'intervals': {}}
    for level in LEVELS:
        key = str(round(level * 100))
        overall = interval_metrics(rows, key)
        report['intervals'][key] = {
            'nominal_coverage': level, 'overall': overall,
            'coverage_week_bootstrap_95pct_ci': week_coverage_interval(rows, key),
            'high_pm': interval_metrics(rows.loc[rows.pm25.ge(35)], key),
            'fire_window_2025_03_22_to_31': interval_metrics(rows.loc[rows.date.between('2025-03-22', '2025-03-31')], key),
            'seasons': {s: interval_metrics(q, key) for s, q in rows.assign(season=rows.date.dt.month.map(SEASONS)).groupby('season')},
            'months': {str(m): interval_metrics(q, key) for m, q in rows.groupby(rows.date.dt.month)},
            'districts': {str(c): interval_metrics(q, key) for c, q in rows.groupby('sgg_code')},
            'nominal_minus_empirical_coverage': level - overall['coverage'],
        }
    report.update(calibration=calibration, scope=SCOPE, deployment_approved=False,
                  full_acceptance=False, new_independent_test=False, policy_effect_validated=False,
                  operational_forecast_validated=False, coverage_guaranteed=False,
                  limitations=['Configuration and 2024/2025 outcomes were previously inspected for v4 development',
                               'Point model intentionally ends in 2023 to keep 2024 calibration out of training',
                               'Spatial/time dependence and distribution shift invalidate an unconditional conformal guarantee',
                               'Week bootstrap preserves within-week correlation, not all between-week dependence',
                               'Evaluation requires valid observed targets; inference does not',
                               'No new 2026 targets accessed; no refit on calibration data'])
    return report


def run(directory=OUT):
    directory = Path(directory).resolve()
    if not directory.is_relative_to((DATA / 'models').resolve()):
        raise ValueError('Experiment must be under clicomap/data/models')
    if directory.exists():
        raise ValueError('Experiment already exists; do not overwrite attempted experiments')
    frozen, sources = verified_inputs()
    frame = historical_frame(frozen)
    config = dict(frozen['selected'])
    train = subset_train(frame, 2024, config)
    cal = frame.loc[frame.training_eligible & frame.date.dt.year.eq(2024)].copy()
    if train.date.max() >= cal.date.min() or cal.date.nunique() != 366:
        raise ValueError('Training/calibration split is incomplete or overlapping')
    sources.update({name: fingerprint(path) for name, path in {
        'base_features': CACHE, 'cache_metadata': CACHE.with_suffix('.json'),
        'control_freeze': CONTROL / 'freeze.json', 'protocol_code': Path(__file__),
        'interval_code': Path(__file__).with_name('prediction_intervals.py'),
        'common_code': Path(__file__).with_name('common.py'),
        'baseline_validation_code': Path(__file__).with_name('baseline_validation.py'),
        'scoring_code': Path(__file__).with_name('model.py'),
    }.items()})
    protocol = {
        'created_at': pd.Timestamp.now(tz='UTC').isoformat(), 'config': config,
        'train_start': '2018-01-01', 'train_end': '2023-12-31',
        'calibration': ['2024-01-01', '2024-12-31'], 'reused_test': ['2025-01-01', '2025-12-31'],
        'levels': list(LEVELS), 'score': 'abs(y-prediction)/sqrt(max(prediction,1))',
        'quantile': 'ceil((n+1)*level)-th ascending calibration score',
        'bounds': '[max(0,prediction-q*sqrt(max(prediction,1))), prediction+q*sqrt(max(prediction,1))]',
        'candidates': 1, 'selection': 'No grid search or interval tuning on 2025 scores',
        'diagnostics': ['all rows', 'seasons', 'months', 'districts', 'PM>=35', '2025-03-22..31', 'weekly bootstrap'],
        'point_acceptance_criteria': fingerprint(CRITERIA), 'interval_acceptance': 'Diagnostic only; no deployment approval rule',
        'sources': sources, 'scope': SCOPE, 'fresh_2026_targets_read': False,
        'method_reference': 'https://arxiv.org/abs/2107.07511',
        'versions': {'sklearn': sklearn.__version__, 'numpy': np.__version__, 'pandas': pd.__version__},
    }
    # Created before fitting; an interrupted or failed attempt cannot be silently overwritten.
    write_json(directory / 'protocol.json', protocol)
    print('Training fixed v4 configuration on 2018-2023...', flush=True)
    point = fit_candidate(train, config)
    if point['columns'] != frozen['feature_columns']:
        raise ValueError('Training feature order differs from v4')
    model_path = directory / 'point_model.joblib'
    joblib.dump(point, model_path, compress=3)
    cal_rows = evaluation_frame(train, cal, predict(point, cal))
    write_frame(directory / 'calibration_predictions.parquet', cal_rows)
    calibration = calibrate(cal_rows, point['train_end'], fingerprint(model_path)['sha256'])
    write_json(directory / 'calibration.json', calibration)
    regions = frame[['sgg_code', 'region_id']].drop_duplicates().set_index('sgg_code').region_id.to_dict()
    if len(regions) != frame.sgg_code.nunique():
        raise ValueError('Inconsistent district encoding')
    files = {**sources, **{name: fingerprint(directory / filename) for name, filename in {
        'point_model': 'point_model.joblib', 'calibration': 'calibration.json', 'protocol': 'protocol.json',
        'calibration_predictions': 'calibration_predictions.parquet',
    }.items()}}
    write_json(directory / 'freeze.json', {
        'created_at': pd.Timestamp.now(tz='UTC').isoformat(), 'files': files,
        'feature_columns': point['columns'], 'regions': regions, 'scope': SCOPE,
        'point_train_end': point['train_end'], 'calibration_end': calibration['calibration_end'],
        'deployment_approved': False, 'full_acceptance': False, 'policy_effect_validated': False,
        'operational_forecast_validated': False, 'fresh_2026_targets_read': False,
    })
    # Keep this exact point model for both calibration and all subsequent predictions.
    bundle = load_bundle(directory)
    test_all = frame.loc[frame.date.dt.year.eq(2025)].copy()
    input_columns = ['sgg_code', 'date', *point['columns']]
    output = predict_frame(bundle, test_all[input_columns])
    direct = predict(point, test_all)
    np.testing.assert_array_equal(output.prediction.to_numpy(), direct)
    write_frame(directory / 'hindcast_2025_all_rows.parquet', output)
    test = test_all.loc[test_all.training_eligible].copy()
    scored = evaluation_frame(train, test, predict(point, test))
    scored = add_intervals(scored, calibration)
    write_frame(directory / 'evaluation_2025_predictions.parquet', scored)
    point_report = assess(scored, json.loads(CRITERIA.read_text(encoding='utf-8')))
    write_json(directory / 'point_2025.json', point_report)
    report = diagnostics(scored, calibration)
    report.update(requested_rows=len(output), evaluated_rows=len(scored),
                  target_unavailable_rows=len(output) - len(scored), point_metrics=point_report['overall'],
                  point_gate_failures=point_report['failures'], saved_model_roundtrip_exact=True)
    write_json(directory / 'evaluation_2025.json', report)
    # A real, target-free smoke-event input to exercise the public inference CLI.
    sample = test_all.loc[test_all.date.eq('2025-03-26'), input_columns]
    write_frame(directory / 'example_features_2025_03_26.parquet', sample)
    verified_inputs()
    write_json(directory / 'result.json', {
        'completed': True, 'model_created': True, 'point_metrics': report['point_metrics'],
        'coverage': {k: v['overall'] for k, v in report['intervals'].items()},
        'roundtrip_exact': True, 'existing_v4_preserved': True, 'ui_updated': False,
        'full_acceptance': False, 'deployment_approved': False, 'new_independent_test': False,
        'evaluation': fingerprint(directory / 'evaluation_2025.json'),
        'predictions': fingerprint(directory / 'evaluation_2025_predictions.parquet'),
        'freeze': fingerprint(directory / 'freeze.json'),
    })
    print(json.dumps({'point': report['point_metrics'],
                      'intervals': {k: v['overall'] for k, v in report['intervals'].items()},
                      'directory': str(directory)}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--output-dir', type=Path, default=OUT)
    run(parser.parse_args().output_dir)
