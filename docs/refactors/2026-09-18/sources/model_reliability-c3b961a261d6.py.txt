"""Prespecified cutoff-reconstruction experiments: intervals, then high-PM mixture.

No target-day weather or post-20:00 observation/QC enters predictors. Historical
finalized observations still lack original receipt/version evidence: these are
research replays, never claimed as validated operational forecasts.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from .common import DATA, ROOT, PROCESSED, fingerprint, validate_keys, write_frame, write_json
from .forecast_contract import CONTRACT, STATIC
from .improvement_features import exact_lag
from .model import scores
from .model_improvement import SEASONS, paired_week_bootstrap
from .prediction_intervals import corrected_quantile, interval_metrics, week_coverage_interval

OUT = DATA / 'models/reliability_replay_v1'
HISTORY = PROCESSED / 'forecast_readiness_v1/cutoff_history.parquet'
CACHE = PROCESSED / 'model_improvement/historic_features.parquet'
STATE_COLS = ['pm_mean_01_20', 'pm_valid_hours_01_20', 'pm_max_01_20',
              'no2_mean_01_20', 'co_mean_01_20', 'o3_mean_01_20',
              'pm_mean_01_06', 'pm_mean_15_20', 'pm_contributing_stations', 'pm_late_minus_early']
COLUMNS = [*sorted(STATIC), *STATE_COLS, 'pm_lag2', 'pm_lag3', 'pm_lag7',
           'pm_prior_complete7_mean', 'pm_prior_complete7_max', 'pm_prior_complete7_count']
QUANTILES = (.025, .05, .95, .975)
METHODS = ('scaled', 'cqr', 'cqr_season_risk')
SCOPE = '21 KST cutoff reconstruction from finalized historical observations; issue-time publication/version unverified'


def frame():
    from .model_intervals import verified_inputs
    verified_inputs()
    metadata = json.loads(HISTORY.with_suffix('.json').read_text(encoding='utf-8'))
    for stamp in [metadata['output'], *[p[k] for p in metadata['partitions'] for k in ('source', 'code', 'crosswalk', 'output')]]:
        if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
            raise ValueError('Cutoff history lineage changed')
    keep = ['sgg_code', 'date', 'pm25', *sorted(STATIC), 'pm_lag2', 'pm_lag3', 'pm_lag7']
    base = pd.read_parquet(CACHE, columns=keep).sort_values(['date', 'sgg_code']).reset_index(drop=True)
    past = pd.concat([exact_lag(base, ['pm25'], k).pm25 for k in range(2, 9)], axis=1)
    base['pm_prior_complete7_mean'] = past.mean(axis=1)
    base['pm_prior_complete7_max'] = past.max(axis=1)
    base['pm_prior_complete7_count'] = past.count(axis=1)
    state = pd.read_parquet(HISTORY)
    validate_keys(state)
    result = base.merge(state[['sgg_code', 'date', *STATE_COLS]], on=['sgg_code', 'date'], how='left', validate='one_to_one')
    if np.isinf(result[COLUMNS].to_numpy(dtype=float)).any():
        raise ValueError('Infinite features')
    return result


def estimator(classifier=False, **kwargs):
    cls = HistGradientBoostingClassifier if classifier else HistGradientBoostingRegressor
    return cls(max_iter=220, learning_rate=.07, max_leaf_nodes=31, min_samples_leaf=80,
               l2_regularization=5, early_stopping=False,
               categorical_features=['region_id', 'province_id'], random_state=1926, **kwargs)


def logit(p):
    p = np.clip(np.asarray(p), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p)).reshape(-1, 1)


def fit(train, columns=None):
    columns = COLUMNS if columns is None else list(columns)
    if {'date', 'pm25', 'sgg_code'} & set(columns) or len(columns) != len(set(columns)):
        raise ValueError('Invalid model feature allowlist')
    if train.date.nunique() < 730:
        raise ValueError('At least two training years required')
    if not np.isfinite(train.pm25).all() or train.pm25.lt(0).any():
        raise ValueError('Invalid training targets')
    bundle = {'columns': columns, 'train_end': str(train.date.max().date()), 'scope': SCOPE}
    with threadpool_limits(limits=4):
        print('  fitting cutoff Poisson control', flush=True)
        bundle['base'] = estimator(loss='poisson').fit(train[columns], train.pm25)
        bundle['quantiles'] = {}
        for q in QUANTILES:
            print(f'  fitting quantile {q}', flush=True)
            bundle['quantiles'][q] = estimator(loss='quantile', quantile=q).fit(train[columns], train.pm25)
        # Probability calibration is reserved WITHIN the training period only.
        # The subsequent full calibration year remains untouched by every model.
        pcal_start = train.date.max().normalize() - pd.Timedelta(days=179)
        ptrain, pcal = train.loc[train.date.lt(pcal_start)], train.loc[train.date.ge(pcal_start)]
        for sub in (ptrain, pcal):
            if sub.pm25.ge(35).nunique() != 2:
                raise ValueError('Probability training/calibration needs both outcomes')
        print('  fitting high-PM probability and experts', flush=True)
        bundle['classifier'] = estimator(classifier=True).fit(ptrain[columns], ptrain.pm25.ge(35))
        raw = bundle['classifier'].predict_proba(pcal[columns])[:, 1]
        bundle['probability_calibrator'] = LogisticRegression(C=1., random_state=1926).fit(logit(raw), pcal.pm25.ge(35))
        bundle['probability_calibration_start'] = str(pcal_start.date())
        bundle['low'] = estimator(loss='poisson').fit(train.loc[train.pm25.lt(35), columns], train.loc[train.pm25.lt(35), 'pm25'])
        bundle['high'] = estimator(loss='poisson').fit(train.loc[train.pm25.ge(35), columns], train.loc[train.pm25.ge(35), 'pm25'])
    return bundle


def outputs(bundle, x):
    if x.date.min() <= pd.Timestamp(bundle['train_end']):
        raise ValueError('Predictions must be after model training')
    with threadpool_limits(limits=4):
        values = x[bundle['columns']]
        base = bundle['base'].predict(values)
        raw = bundle['classifier'].predict_proba(values)[:, 1]
        p = bundle['probability_calibrator'].predict_proba(logit(raw))[:, 1]
        mixture = (1 - p) * bundle['low'].predict(values) + p * bundle['high'].predict(values)
        q = np.column_stack([bundle['quantiles'][a].predict(values) for a in QUANTILES])
    if not np.isfinite(np.column_stack([base, p, mixture, q])).all():
        raise ValueError('Nonfinite model outputs; do not drop failed predictions')
    crossing = int((np.diff(q, axis=1) < 0).any(axis=1).sum())
    q = np.maximum(0, np.sort(q, axis=1))  # Prespecified monotone quantile repair.
    return {'base': base, 'mixture': mixture, 'probability': p, 'raw_probability': raw,
            'quantiles': q, 'quantile_crossing_rows': crossing}


def groups(dates, prediction):
    season = pd.Series(dates).dt.month.map(SEASONS).to_numpy()
    risk = np.digitize(prediction, [15., 35.])
    return np.array([f'{s}_{r}' for s, r in zip(season, risk)])


def calibrate(x, predicted, point, method):
    p, y, q = predicted[point], x.pm25.to_numpy(), predicted['quantiles']
    g = groups(x.date, p)
    result = {'method': method, 'point': point, 'calibration_end': str(x.date.max().date()),
              'coverage_guaranteed': False, 'levels': {}}
    for key, lo_col, hi_col in [('90', 1, 2), ('95', 0, 3)]:
        if method == 'scaled':
            residual = np.abs(y - p) / np.sqrt(np.maximum(p, 1))
        else:
            # Nonnegative CQR correction: allow expansion, never negative shrinkage.
            residual = np.maximum.reduce([q[:, lo_col] - y, y - q[:, hi_col], np.zeros(len(y))])
        level = int(key) / 100
        entry = {'global': corrected_quantile(residual, level), 'groups': {}}
        if method == 'cqr_season_risk':
            for label in sorted(set(g)):
                mask = g == label
                if mask.sum() >= 200 and x.loc[mask, 'date'].nunique() >= 20:
                    entry['groups'][label] = corrected_quantile(residual[mask], level)
        result['levels'][key] = entry
    return result


def intervals(x, predicted, calibration):
    if x.date.min() <= pd.Timestamp(calibration['calibration_end']):
        raise ValueError('Evaluation must be strictly after interval calibration')
    p, q = predicted[calibration['point']], predicted['quantiles']
    out = x[['sgg_code', 'date']].copy()
    out['prediction'] = p
    out['high_pm_probability'] = predicted['probability']
    out['missing_history_features'] = x[STATE_COLS].isna().sum(axis=1).to_numpy()
    out['status'] = 'research_cutoff_reconstruction'
    labels = groups(x.date, p)
    for key, lc, uc in [('90', 1, 2), ('95', 0, 3)]:
        entry = calibration['levels'][key]
        correction = np.array([entry['groups'].get(s, entry['global']) for s in labels])
        if calibration['method'] == 'scaled':
            radius = correction * np.sqrt(np.maximum(p, 1))
            lo, hi = p - radius, p + radius
        else:
            lo, hi = q[:, lc] - correction, q[:, uc] + correction
        out['lower_' + key], out['upper_' + key] = np.maximum(0, lo), hi
    # Preserve nesting without decreasing either interval's coverage.
    out['lower_95'] = np.minimum(out.lower_95, out.lower_90)
    out['upper_95'] = np.maximum(out.upper_95, out.upper_90)
    return out


def report(rows):
    if not np.isfinite(rows[['pm25', 'prediction', 'lower_90', 'upper_90', 'lower_95', 'upper_95']]).all().all():
        raise ValueError('Invalid scored row; no silent exclusion')
    result = {'point': scores(rows.pm25, rows.prediction), 'intervals': {},
              'high_point': scores(rows.loc[rows.pm25.ge(35), 'pm25'], rows.loc[rows.pm25.ge(35), 'prediction'])}
    for key in ['90', '95']:
        result['intervals'][key] = {'overall': interval_metrics(rows, key),
            'high_pm': interval_metrics(rows.loc[rows.pm25.ge(35)], key),
            'seasons': {s: interval_metrics(q, key) for s, q in rows.assign(season=rows.date.dt.month.map(SEASONS)).groupby('season')}}
    y, p = rows.pm25.ge(35).to_numpy(), rows.high_pm_probability.to_numpy()
    event = p >= .5  # Fixed diagnostic threshold, not chosen on test recall.
    result['probability'] = {'brier': float(np.mean((p - y) ** 2)), 'threshold': .5,
        'recall': float(event[y].mean()) if y.any() else None,
        'false_positive_rate': float(event[~y].mean()) if (~y).any() else None,
        'precision': float(y[event].mean()) if event.any() else None,
        'bins': [{'lower': float(a), 'upper': float(a + .1), 'n': int(m.sum()),
                  'mean_probability': float(p[m].mean()), 'event_rate': float(y[m].mean())}
                 for a in np.arange(0, 1, .1) if (m := ((p >= a) & (p < a + .1 + (1e-12 if a > .89 else 0)))).any()]}
    return result


def run_fold(data, year, directory, columns=None):
    train = data.loc[data.date.dt.year.lt(year - 1) & data.pm25.notna()].copy()
    cal = data.loc[data.date.dt.year.eq(year - 1) & data.pm25.notna()].copy()
    test_all = data.loc[data.date.dt.year.eq(year)].copy()
    if train.date.max() >= cal.date.min() or cal.date.max() >= test_all.date.min():
        raise ValueError('Temporal split overlap')
    print(f'Fold {year}: train={len(train)}, calibrate={len(cal)}, predict={len(test_all)}', flush=True)
    bundle = fit(train, columns)
    path = directory / f'model_{year}.joblib'
    joblib.dump(bundle, path, compress=3)
    cp, tp = outputs(bundle, cal), outputs(bundle, test_all)
    restored = outputs(joblib.load(path), test_all.tail(500))
    for key in ['base', 'mixture', 'quantiles', 'probability']:
        np.testing.assert_array_equal(tp[key][-500:], restored[key])
    results = {}
    calibrations = {}
    for point in ['base', 'mixture']:
        for method in METHODS:
            key = point + '_' + method
            c = calibrate(cal, cp, point, method)
            c.update(model_sha256=fingerprint(path)['sha256'], train_end=bundle['train_end'])
            calibrations[key] = c
            out = intervals(test_all, tp, c)
            out['pm25'] = test_all.pm25.to_numpy()
            out['reference_prediction'] = tp['base']
            out['pm_lag2'] = test_all.pm_lag2.to_numpy()
            write_frame(directory / f'{key}_{year}.parquet', out)
            observed = out.loc[out.pm25.notna()].copy()
            results[key] = report(observed)
            results[key]['requested_rows'] = len(out)
            results[key]['unobserved_rows'] = int(out.pm25.isna().sum())
            results[key]['quantile_crossing_rows_before_repair'] = tp['quantile_crossing_rows']
    write_json(directory / f'calibrations_{year}.json', calibrations)
    write_json(directory / f'results_{year}.json', results)
    print(json.dumps({'year': year, 'results': {k: {'rmse': v['point']['rmse'],
        'coverage95': v['intervals']['95']['overall']['coverage'],
        'width95': v['intervals']['95']['overall']['mean_width'],
        'high_coverage95': v['intervals']['95']['high_pm']['coverage']} for k, v in results.items()}}), flush=True)
    return results


def select(development):
    def average(key, *path):
        vals = []
        for fold in development.values():
            val = fold[key]
            for part in path:
                val = val[part]
            vals.append(val)
        return float(np.mean(vals))
    control = 'base_scaled'
    eligible = [control]
    for method in METHODS[1:]:
        key = 'base_' + method
        if (average(key, 'intervals', '95', 'overall', 'coverage') >= average(control, 'intervals', '95', 'overall', 'coverage') - .005
            and average(key, 'intervals', '95', 'high_pm', 'coverage') >= average(control, 'intervals', '95', 'high_pm', 'coverage')
            and all(min(fold[key]['intervals']['95']['seasons'][s]['coverage'] - fold[control]['intervals']['95']['seasons'][s]['coverage']
                        for s in SEASONS.values()) >= -.01 for fold in development.values())):
            eligible.append(key)
    chosen = min(eligible, key=lambda k: (average(k, 'intervals', '95', 'overall', 'mean_interval_score'), k != control))
    method = chosen.removeprefix('base_')
    mixture = 'mixture_' + method
    promote = all(average(mixture, 'point', metric) <= average(chosen, 'point', metric) for metric in ['rmse', 'mae'])
    promote &= any(average(mixture, 'point', metric) < average(chosen, 'point', metric) for metric in ['rmse', 'mae'])
    promote &= all(abs(fold[mixture]['high_point']['bias']) <= abs(fold[chosen]['high_point']['bias']) for fold in development.values())
    return {'interval_selected': method, 'interval_eligible': eligible,
            'point_selected': 'mixture' if promote else 'base',
            'selected_key': mixture if promote else chosen, 'mixture_passed_development_guards': bool(promote)}


def run(directory=OUT):
    directory = Path(directory).resolve()
    if not directory.is_relative_to((DATA / 'models').resolve()) or directory.exists():
        raise ValueError('Use a new experiment directory under data/models')
    data = frame()
    write_json(directory / 'protocol.json', {'scope': SCOPE, 'contract': fingerprint(CONTRACT),
        'source_history': fingerprint(HISTORY), 'base_cache': fingerprint(CACHE), 'code': fingerprint(__file__),
        'feature_columns': COLUMNS, 'development_years': [2023, 2024],
        'folds': 'train 2018..Y-2; calibrate Y-1; validate Y. No fitting on the calibration year',
        'methods': list(METHODS), 'quantiles': list(QUANTILES),
        'point_candidates': ['Poisson baseline', 'probability-weighted low/high PM experts'],
        'interval_selection': 'Mean 95% interval score with overall coverage >=control-0.005, high-PM coverage >=control; every fold/season coverage >=control-0.01',
        'point_selection': 'After interval selection: mixture must not worsen mean development RMSE/MAE (one must improve) or absolute high-PM bias in either fold; otherwise baseline',
        'grouping': 'season x predicted point bins <15,15..35,>=35; >=200 rows and >=20 days else global; never group by observed evaluation PM',
        'quantile_repair': 'sort four predicted quantiles; clamp nonnegative; nonnegative conformal corrections; nest 95 around 90',
        'probability_calibration': 'Last 180 days of training reserved from classifier fitting; logistic calibration. Experts use training only.',
        '2025_role': 'Previously inspected diagnostic, not selection; all prespecified variants reported after freezing selection',
        'fresh_2026_targets_read': False, 'operational_forecast_validated': False,
        'coverage_guaranteed': False, 'deployment_approved': False})
    development = {str(y): run_fold(data, y, directory) for y in [2023, 2024]}
    selection = select(development)
    write_json(directory / 'selection_before_2025.json', selection)
    diagnostic = run_fold(data, 2025, directory)
    selected = selection['selected_key']
    rows = pd.read_parquet(directory / f'{selected}_2025.parquet').dropna(subset=['pm25'])
    summary = {'selection': selection, 'selected_2025': diagnostic[selected],
        'cutoff_control_2025': diagnostic['base_scaled'],
        'coverage95_week_bootstrap': week_coverage_interval(rows, '95'),
        'point_vs_cutoff_base_week_bootstrap': paired_week_bootstrap(rows, 'reference_prediction'),
        'point_vs_available_complete_day_week_bootstrap': paired_week_bootstrap(rows, 'pm_lag2'),
        'extreme_fire_window': report(rows.loc[rows.date.between('2025-03-22', '2025-03-31')]),
        'scope': SCOPE, 'existing_v4_preserved': True, 'operational_forecast_validated': False,
        'coverage_guaranteed': False, 'deployment_approved': False, 'new_independent_test': False,
        'completed': True, 'fresh_2026_targets_read': False}
    write_json(directory / 'result.json', summary)
    write_json(directory / 'freeze.json', {'files': {p.name: fingerprint(p) for p in directory.iterdir() if p.is_file()},
        'feature_columns': COLUMNS, 'selection': selection, 'scope': SCOPE, 'deployment_approved': False})
    print(json.dumps({'completed': True, 'selection': selection, 'point': summary['selected_2025']['point']}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--output-dir', type=Path, default=OUT)
    run(parser.parse_args().output_dir)
