"""Time-ordered nonlinear PM hindcast experiments with frozen acceptance criteria.

Separate from causal policy scenarios. Run develop before evaluate-fresh; a saved
freeze is required. No random early-stopping split or held-out target preprocessing.
"""
import argparse
import json
from pathlib import Path
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from .common import DATA, ROOT, PROCESSED, fingerprint, write_frame, write_json
from .baseline_validation import geographic_block, seasonal_prediction
from .improvement_features import IMPROVED, build_features, fresh_panel
from .model import scores

OUT = DATA / 'models/improvement_v1'
CRITERIA = ROOT / 'examples/model_acceptance_v1.json'
SEASONS = {12:'winter',1:'winter',2:'winter',3:'spring',4:'spring',5:'spring',
           6:'summer',7:'summer',8:'summer',9:'autumn',10:'autumn',11:'autumn'}
# Fixed small grid: compare nonlinear meteorology, observation memory, then capacity.
CANDIDATES = [
    {'name':'weather_poisson', 'lags':False, 'max_iter':180, 'max_leaf_nodes':31, 'years':6},
    {'name':'lag_poisson', 'lags':True, 'max_iter':220, 'max_leaf_nodes':31, 'years':6},
    {'name':'lag_poisson_deeper', 'lags':True, 'max_iter':320, 'max_leaf_nodes':63, 'years':6},
]


def columns_for(frame, config):
    excluded = {'sgg_code', 'date', 'pm25', 'training_eligible'}
    return [c for c in frame.columns if c not in excluded and (config['lags'] or not c.startswith('pm_'))]


def fit_candidate(train, config):
    if train.date.nunique() < 365 or not np.isfinite(train.pm25).all() or train.pm25.lt(0).any():
        raise ValueError('Require a year of finite nonnegative real training outcomes')
    columns = columns_for(train, config)
    model = HistGradientBoostingRegressor(loss='poisson', learning_rate=.07,
        max_iter=config['max_iter'], max_leaf_nodes=config['max_leaf_nodes'],
        min_samples_leaf=80, l2_regularization=5, early_stopping=False,
        categorical_features=['region_id', 'province_id'], random_state=1926)
    with threadpool_limits(limits=4):
        model.fit(train[columns], train.pm25)
    return {'estimator':model, 'columns':columns, 'config':config,
            'train_end':str(train.date.max().date()), 'train_rows':len(train),
            'policy_effect_validated':False, 'operational_forecast_validated':False}


def predict(bundle, frame):
    with threadpool_limits(limits=4):
        return bundle['estimator'].predict(frame[bundle['columns']])


def evaluation_frame(train, test, prediction):
    out = test[['sgg_code', 'date', 'pm25']].copy()
    out['prediction'] = prediction
    out['previous_calendar_day_pm25'] = test.pm_lag1
    out['training_region_month_mean'] = seasonal_prediction(train, test)
    return out


def paired_week_bootstrap(frame, reference, draws=600):
    """Paired weekly cluster resampling; districts within each week stay together."""
    q = frame.loc[np.isfinite(frame[reference]) & np.isfinite(frame.prediction)].copy()
    if q.empty:
        return None
    q['week'] = q.date.dt.to_period('W-SUN').astype(str)
    q['model_sq'] = (q.prediction - q.pm25) ** 2
    q['ref_sq'] = (q[reference] - q.pm25) ** 2
    blocks = q.groupby('week').agg(m=('model_sq','sum'), r=('ref_sq','sum'), n=('pm25','size')).to_numpy()
    if len(blocks) < 4:
        return None
    rng = np.random.default_rng(92026)
    ix = rng.integers(0, len(blocks), size=(draws, len(blocks)))
    sums = blocks[ix].sum(axis=1)
    differences = np.sqrt(sums[:, 0] / sums[:, 2]) - np.sqrt(sums[:, 1] / sums[:, 2])
    return {'lower':float(np.quantile(differences, .025)), 'upper':float(np.quantile(differences, .975)),
            'blocks':len(blocks), 'draws':draws,
            'note':'95% paired week-cluster interval; assumes between-week dependence is limited'}


def assess(frame, criteria):
    t = criteria['criteria']
    finite = np.isfinite(frame.prediction)
    if not np.isfinite(frame.pm25).all() or frame.pm25.lt(0).any():
        raise ValueError('Invalid evaluation targets')
    report = {'n':len(frame), 'days':int(frame.date.nunique()),
              'start':str(frame.date.min().date()), 'end':str(frame.date.max().date()),
              'overall':scores(frame.loc[finite, 'pm25'], frame.loc[finite, 'prediction']),
              'references':{}, 'seasons':{}, 'criteria':{}}
    checks = report['criteria']
    checks['coverage'] = bool(finite.mean() >= t['prediction_coverage_of_eligible_rows_min'])
    checks['nonnegative_finite'] = bool((finite & frame.prediction.ge(0)).mean() >= t['finite_nonnegative_prediction_fraction'])
    checks['bias'] = bool(abs(report['overall']['bias']) <= t['absolute_bias_max_ug_m3'])
    for reference in criteria['references']:
        q = frame.loc[finite & np.isfinite(frame[reference])]
        if q.empty:
            checks['rmse_' + reference] = False
            continue
        m, b = scores(q.pm25, q.prediction), scores(q.pm25, q[reference])
        improvement = 1 - m['rmse'] / b['rmse'] if b['rmse'] else None
        ci = paired_week_bootstrap(q, reference)
        report['references'][reference] = {'n':len(q), 'model':m, 'reference':b,
            'rmse_improvement':improvement, 'rmse_difference_95pct_ci':ci}
        checks['rmse_' + reference] = bool(improvement is not None and improvement >= t['rmse_improvement_over_each_reference_min'])
        checks['bootstrap_' + reference] = bool(ci and ci['upper'] <= t['paired_week_block_bootstrap_rmse_difference_ci_upper_max'])
        if reference == 'previous_calendar_day_pm25':
            checks['mae_persistence'] = bool(b['mae'] > 0 and 1 - m['mae'] / b['mae'] >= t['mae_improvement_over_persistence_min'])
    high = frame.loc[finite & frame.pm25.ge(t['high_pm_threshold_ug_m3'])]
    report['high_pm'] = scores(high.pm25, high.prediction) if len(high) else None
    checks['high_pm_rmse'] = bool(len(high) and report['high_pm']['rmse'] <= t['high_pm_rmse_max_ug_m3'])
    checks['high_pm_bias'] = bool(len(high) and abs(report['high_pm']['bias']) <= t['high_pm_absolute_bias_max_ug_m3'])
    for season, q in frame.assign(season=frame.date.dt.month.map(SEASONS)).groupby('season'):
        q = q.loc[finite.reindex(q.index) & np.isfinite(q.previous_calendar_day_pm25)]
        if len(q):
            m, b = scores(q.pm25,q.prediction), scores(q.pm25,q.previous_calendar_day_pm25)
            ratio = m['rmse'] / b['rmse'] if b['rmse'] else None
            report['seasons'][season] = {'n':len(q), 'model':m, 'persistence':b, 'ratio':ratio}
    checks['seasons_observed'] = bool(report['seasons'] and all(s['ratio'] is not None and s['ratio'] <= t['season_rmse_ratio_to_persistence_max'] for s in report['seasons'].values()))
    district_rows = []
    for code, q in frame.groupby('sgg_code'):
        q = q.loc[np.isfinite(q.prediction) & np.isfinite(q.previous_calendar_day_pm25)]
        if q.date.nunique() >= t['district_min_evaluation_days']:
            m, b = scores(q.pm25,q.prediction), scores(q.pm25,q.previous_calendar_day_pm25)
            district_rows.append({'sgg_code':code, 'days':int(q.date.nunique()), 'model':m, 'persistence':b,
                                  'not_worse':m['rmse'] <= b['rmse']})
    fraction = float(np.mean([r['not_worse'] for r in district_rows])) if district_rows else None
    report['district_fraction_not_worse'] = fraction
    report['districts'] = district_rows
    checks['districts'] = bool(fraction is not None and fraction >= t['district_fraction_not_worse_than_persistence_min'])
    report['unassessed_seasons'] = sorted(set(SEASONS.values()) - set(report['seasons']))
    report['all_available_criteria_pass'] = all(checks.values())
    report['failures'] = [key for key, value in checks.items() if not value]
    return report


def historic_features():
    path = PROCESSED / 'model_panel.parquet'
    cache = IMPROVED / 'historic_features.parquet'
    meta = cache.with_suffix('.json')
    source = {'panel':fingerprint(path), 'feature_code':fingerprint(Path(__file__).with_name('improvement_features.py'))}
    if cache.exists() and meta.exists() and json.loads(meta.read_text()) == source:
        return pd.read_parquet(cache)
    features = build_features(pd.read_parquet(path))
    write_frame(cache, features)
    write_json(meta, source)
    return features


def subset_train(frame, year, config):
    return frame.loc[frame.training_eligible & frame.date.dt.year.lt(year)
                     & frame.date.dt.year.ge(year - config['years'])].copy()


def develop(directory=OUT):
    directory = Path(directory)
    if (directory / 'freeze.json').exists():
        raise ValueError('Experiment is already frozen. Use a new explicit directory for a new experiment.')
    directory.mkdir(parents=True, exist_ok=True)
    criteria = json.loads(CRITERIA.read_text())
    frame = historic_features()
    write_json(directory / 'candidate_protocol.json', {'candidates':CANDIDATES, 'criteria':criteria,
        'criteria_fingerprint':fingerprint(CRITERIA), 'started_at':pd.Timestamp.now(tz='UTC').isoformat(),
        'selection':'lowest mean RMSE across 2023 and 2024; no 2025/2026 score used'})
    experiments = []
    for config in CANDIDATES:
        rows = []
        for year in criteria['development_years']:
            start = time.monotonic()
            train = subset_train(frame, year, config)
            test = frame.loc[frame.training_eligible & frame.date.dt.year.eq(year)].copy()
            fitted = fit_candidate(train, config)
            scored = evaluation_frame(train, test, predict(fitted, test))
            report = assess(scored, criteria)
            rows.append({'year':year, 'report':report})
            write_frame(directory / f'{config["name"]}_{year}_predictions.parquet', scored)
            print(json.dumps({'candidate':config['name'], 'year':year, 'seconds':round(time.monotonic()-start),
                              'overall':report['overall'], 'failures':report['failures']}), flush=True)
        experiments.append({'config':config, 'folds':rows,
                            'selection_rmse':float(np.mean([r['report']['overall']['rmse'] for r in rows]))})
        write_json(directory / 'development.json', experiments)
    winner = min(experiments, key=lambda r:r['selection_rmse'])['config']
    # Freeze selection before inspecting reused 2025 and fresh 2026 outcomes.
    train = subset_train(frame, 2026, winner)
    fitted = fit_candidate(train, winner)
    model_path = directory / 'model.joblib'
    joblib.dump(fitted, model_path, compress=3)
    restored = joblib.load(model_path)  # trusted local artifact only
    if not np.array_equal(predict(fitted, train.tail(1000)), predict(restored, train.tail(1000))):
        raise AssertionError('Saved-model roundtrip failed')
    freeze = {'created_at':pd.Timestamp.now(tz='UTC').isoformat(), 'selected':winner,
              'model':fingerprint(model_path), 'criteria':fingerprint(CRITERIA),
              'historical_panel':fingerprint(PROCESSED / 'model_panel.parquet'),
              'feature_code':fingerprint(Path(__file__).with_name('improvement_features.py')),
              'evaluation_code':fingerprint(Path(__file__)), 'roundtrip_exact':True,
              'feature_columns':fitted['columns'], 'train_end':fitted['train_end'],
              'fresh_target_used_for_selection':False, 'policy_effect_validated':False,
              'deployment_approved':False}
    write_json(directory / 'freeze.json', freeze)
    year = criteria['reused_benchmark_year']
    train = subset_train(frame, year, winner)
    test = frame.loc[frame.training_eligible & frame.date.dt.year.eq(year)].copy()
    fitted_2025 = fit_candidate(train, winner)
    scored = evaluation_frame(train, test, predict(fitted_2025, test))
    write_frame(directory / 'benchmark_2025_predictions.parquet', scored)
    report = assess(scored, criteria)
    report['role'] = 'Previously inspected benchmark, NOT untouched independent confirmation'
    write_json(directory / 'benchmark_2025.json', report)
    print(json.dumps({'benchmark_2025':report['overall'], 'failures':report['failures']}), flush=True)
    edges = pd.read_parquet(PROCESSED / 'spatial_edges.parquet')
    spatial_train, spatial_test, block = geographic_block(train, test, sorted(frame.sgg_code.unique()), edges)
    spatial_fit = fit_candidate(spatial_train, winner)
    spatial_scored = evaluation_frame(spatial_train, spatial_test, predict(spatial_fit, spatial_test))
    spatial = assess(spatial_scored, criteria)
    spatial['block'] = block
    spatial['interpretation'] = 'Geographic parameter transfer WITH held-out-district historical PM lags available. NOT ungauged/cold-start validation. Seasonal own-region reference is unavailable.'
    write_frame(directory / 'spatial_2025_predictions.parquet', spatial_scored)
    write_json(directory / 'spatial_2025.json', spatial)
    print(json.dumps({'spatial':spatial['overall'], 'selected':winner}), flush=True)


def evaluate_fresh(directory=OUT):
    directory = Path(directory)
    freeze = json.loads((directory / 'freeze.json').read_text())
    if (directory / 'fresh_evaluation_started.json').exists():
        raise ValueError('Fresh test already accessed. It cannot be reused as an untouched holdout.')
    for key, path in [('model', directory / 'model.joblib'), ('criteria',CRITERIA),
                      ('feature_code', Path(__file__).with_name('improvement_features.py')),
                      ('evaluation_code', Path(__file__)), ('historical_panel', PROCESSED / 'model_panel.parquet')]:
        if fingerprint(path)['sha256'] != freeze[key]['sha256']:
            raise ValueError(f'Frozen artifact changed: {key}')
    # Marker deliberately precedes even parsing of fresh PM values.
    write_json(directory / 'fresh_evaluation_started.json', {'at':pd.Timestamp.now(tz='UTC').isoformat(), 'freeze':fingerprint(directory / 'freeze.json')})
    fresh = fresh_panel()
    historical = pd.read_parquet(PROCESSED / 'model_panel.parquet')
    # Seven historical days only for causal lags; not model fitting.
    tail = historical.loc[historical.date.ge(fresh.date.min() - pd.Timedelta(days=7))]
    features = build_features(pd.concat([tail, fresh], ignore_index=True))
    test = features.loc[features.training_eligible & features.date.dt.year.eq(2026)].copy()
    fitted = joblib.load(directory / 'model.joblib')  # never load untrusted external pickle
    train = subset_train(historic_features(), 2026, freeze['selected'])
    scored = evaluation_frame(train, test, predict(fitted, test))
    criteria = json.loads(CRITERIA.read_text())
    report = assess(scored, criteria)
    report['criteria']['fresh_min_days'] = report['days'] >= criteria['criteria']['fresh_test_min_days']
    report['role'] = 'First-access independent temporal test after model freeze; Jan-Feb 2026 only'
    report['limitations'] = ['Only winter observed; all-season confirmation unavailable',
                            '59 days cannot meet the fixed 60-day per-district criterion',
                            'Provisional PM; retrospective ERA5; real-time availability unverified',
                            'Predictive accuracy cannot identify EV or industrial-control causal effects']
    report['all_available_criteria_pass'] = all(report['criteria'].values())
    report['failures'] = [k for k,v in report['criteria'].items() if not v]
    report['full_acceptance'] = report['all_available_criteria_pass'] and not report['unassessed_seasons']
    write_frame(directory / 'fresh_2026_predictions.parquet', scored)
    write_json(directory / 'fresh_2026.json', report)
    print(json.dumps({'fresh_2026':report['overall'], 'high_pm':report['high_pm'], 'failures':report['failures'],
                      'full_acceptance':report['full_acceptance']}), flush=True)


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action', choices=['develop', 'evaluate-fresh'])
    parser.add_argument('--directory', type=Path, default=OUT)
    args = parser.parse_args()
    (develop if args.action == 'develop' else evaluate_fresh)(args.directory)


if __name__ == '__main__':
    main()
