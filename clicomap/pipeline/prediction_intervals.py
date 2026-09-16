"""Chronological residual calibration and trusted, target-free hindcast inference.

The rank correction follows split conformal prediction. Spatial/temporal
exchangeability is NOT established here: nominal coverage is an empirical target,
not a distribution-free guarantee. Inputs are prepared retrospective features.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .common import (ROOT, WEATHER_COLUMNS, daily_dates, fingerprint,
                     require_columns, validate_keys, write_frame, write_json)
from .model_improvement import predict

LEVELS = (0.90, 0.95)
SCOPE = 'Research weather-conditioned hindcast; not an operational forecast or policy response'


def checked_rows(frame, required=()):
    frame = frame.copy().reset_index(drop=True)
    require_columns(frame, ['sgg_code', 'date', *required])
    frame['date'] = daily_dates(frame.date)
    validate_keys(frame)
    if frame.empty:
        raise ValueError('No input rows')
    return frame


def residual_scale(prediction):
    """Fixed before calibration; no target-dependent scale or fitted refit."""
    return np.sqrt(np.maximum(np.asarray(prediction, dtype=float), 1.0))


def corrected_quantile(values, level):
    values = np.asarray(values, dtype=float)
    if not 0 < level < 1 or values.ndim != 1 or not len(values):
        raise ValueError('Invalid calibration level or empty scores')
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError('Calibration scores must be finite and nonnegative')
    rank = math.ceil((len(values) + 1) * level)
    if rank > len(values):
        raise ValueError('Too few calibration scores for a finite interval')
    return float(np.partition(values, rank - 1)[rank - 1])


def calibrate(rows, train_end, point_model_sha256, levels=LEVELS):
    rows = checked_rows(rows, ['pm25', 'prediction'])
    if rows.date.min() <= pd.Timestamp(train_end):
        raise ValueError('Calibration must be strictly after point-model training')
    values = rows[['pm25', 'prediction']].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError('Invalid calibration targets or predictions; do not discard failures')
    errors = np.abs(rows.pm25 - rows.prediction) / residual_scale(rows.prediction)
    return {
        'schema_version': 1, 'point_model_sha256': point_model_sha256,
        'train_end': str(pd.Timestamp(train_end).date()),
        'calibration_start': str(rows.date.min().date()),
        'calibration_end': str(rows.date.max().date()),
        'calibration_rows': len(rows), 'calibration_days': int(rows.date.nunique()),
        'method': 'abs(y-prediction)/sqrt(max(prediction,1)); rank ceil((n+1)*level)',
        'quantiles': {str(round(level * 100)): corrected_quantile(errors, level) for level in levels},
        'nominal_levels': list(levels), 'coverage_guaranteed': False,
        'scope': SCOPE, 'deployment_approved': False, 'policy_effect_validated': False,
        'note': 'Previously inspected development data; dependence and drift require empirical diagnostics',
    }


def add_intervals(rows, calibration, require_future=True):
    out = checked_rows(rows, ['prediction'])
    if require_future and out.date.min() <= pd.Timestamp(calibration['calibration_end']):
        raise ValueError('Prediction dates must be strictly after calibration; overlapping evaluation refused')
    p = out.prediction.to_numpy(dtype=float)
    if np.isinf(p).any() or (p[np.isfinite(p)] < 0).any():
        raise ValueError('Invalid point predictions')
    for key, q in calibration['quantiles'].items():
        if not np.isfinite(q) or q < 0:
            raise ValueError('Invalid interval quantile')
        radius = q * residual_scale(p)
        out[f'lower_{key}'] = np.maximum(0, p - radius)
        out[f'upper_{key}'] = p + radius
    return out


def interval_metrics(rows, key):
    if rows.empty:
        return None
    require_columns(rows, ['pm25', f'lower_{key}', f'upper_{key}'])
    y = rows.pm25.to_numpy(dtype=float)
    if not np.isfinite(y).all() or (y < 0).any():
        raise ValueError('Invalid evaluation targets')
    lo, hi = (rows[c].to_numpy(dtype=float) for c in (f'lower_{key}', f'upper_{key}'))
    valid = np.isfinite(lo) & np.isfinite(hi) & (lo >= 0) & (hi >= lo)
    covered = valid & (y >= lo) & (y <= hi)
    alpha = 1 - int(key) / 100
    width = hi - lo
    score = width + 2 / alpha * (np.maximum(lo - y, 0) + np.maximum(y - hi, 0))
    return {'n': len(rows), 'valid_intervals': int(valid.sum()),
            'coverage': float(covered.mean()),  # denominator includes failed predictions
            'mean_width': float(width[valid].mean()) if valid.any() else None,
            'median_width': float(np.median(width[valid])) if valid.any() else None,
            'mean_interval_score': float(score[valid].mean()) if valid.any() else None,
            'below_lower': int((valid & (y < lo)).sum()),
            'above_upper': int((valid & (y > hi)).sum())}


def week_coverage_interval(rows, key, draws=1000):
    """Resample entire weeks, preserving within-week district correlation."""
    rows = checked_rows(rows, ['pm25', f'lower_{key}', f'upper_{key}'])
    covered = rows.pm25.ge(rows[f'lower_{key}']) & rows.pm25.le(rows[f'upper_{key}'])
    blocks = pd.DataFrame({'week': rows.date.dt.to_period('W-SUN'), 'covered': covered})
    counts = blocks.groupby('week').covered.agg(['sum', 'size']).to_numpy()
    if len(counts) < 4:
        return None
    rng = np.random.default_rng(20260913)
    total = counts[rng.integers(0, len(counts), (draws, len(counts)))].sum(axis=1)
    coverage = total[:, 0] / total[:, 1]
    return {'lower': float(np.quantile(coverage, .025)), 'upper': float(np.quantile(coverage, .975)),
            'blocks': len(counts), 'draws': draws,
            'note': 'Empirical week-cluster bootstrap; between-week dependence may remain'}


def load_bundle(directory):
    """Only load trusted local artifacts, after hashes are checked, before unpickling."""
    directory = Path(directory)
    manifest = json.loads((directory / 'freeze.json').read_text(encoding='utf-8'))
    for name, stamp in manifest['files'].items():
        path = (ROOT / stamp['source_file']).resolve()
        if not path.is_relative_to(ROOT) or fingerprint(path)['sha256'] != stamp['sha256']:
            raise ValueError('Frozen prediction artifact changed: ' + name)
    # Also verify the files actually loaded from this directory (including copies).
    for role, filename in [('point_model', 'point_model.joblib'), ('calibration', 'calibration.json')]:
        stamp = manifest['files'].get(role)
        if not stamp or fingerprint(directory / filename)['sha256'] != stamp['sha256']:
            raise ValueError('Frozen prediction artifact changed: ' + role)
    calibration = json.loads((directory / 'calibration.json').read_text(encoding='utf-8'))
    point_path = directory / 'point_model.joblib'
    if fingerprint(point_path)['sha256'] != calibration['point_model_sha256']:
        raise ValueError('Calibration belongs to a different point model; refitting requires new calibration')
    model = joblib.load(point_path)
    if model['train_end'] != calibration['train_end'] or model['columns'] != manifest['feature_columns']:
        raise ValueError('Point-model contract differs from frozen calibration')
    return {'model': model, 'calibration': calibration, 'manifest': manifest}


def predict_frame(bundle, features):
    """Targets/eligibility are ignored; retain every requested district-day.

    Required weather missing -> explicit unavailable prediction. Missing historic
    state uses the point model's native missing-value handling and is flagged.
    The caller must supply the frozen lag/calendar/geometry feature definitions.
    """
    model, calibration, manifest = (bundle[k] for k in ('model', 'calibration', 'manifest'))
    columns = model['columns']
    if {'pm25', 'training_eligible', 'date', 'sgg_code'} & set(columns):
        raise ValueError('Target or keys cannot be model predictors')
    frame = checked_rows(features, columns)
    if frame.date.min() <= pd.Timestamp(calibration['calibration_end']):
        raise ValueError('Prediction dates must be strictly after calibration')
    if not set(frame.sgg_code) <= set(manifest['regions']):
        raise ValueError('Unknown district; cold-start prediction is not validated')
    expected_region = frame.sgg_code.map(manifest['regions'])
    if not frame.region_id.eq(expected_region).all() or not frame.province_id.eq(frame.sgg_code.str[:2].astype(int)).all():
        raise ValueError('District encoding differs from training geometry')
    for col, expected in [('year', frame.date.dt.year), ('month', frame.date.dt.month),
                          ('weekday', frame.date.dt.dayofweek)]:
        if not frame[col].eq(expected).all():
            raise ValueError('Calendar features differ from target date: ' + col)
    try:
        numeric = frame[columns].to_numpy(dtype=float)
    except (ValueError, TypeError) as exc:
        raise ValueError('Prepared features must be numeric') from exc
    if np.isinf(numeric).any():
        raise ValueError('Infinite input feature')
    eligible = np.isfinite(frame[WEATHER_COLUMNS].to_numpy(dtype=float)).all(axis=1)
    result = frame[['sgg_code', 'date']].copy()
    result['prediction'] = np.nan
    result['status'] = np.where(eligible, 'research_hindcast', 'unavailable_weather')
    state_cols = [c for c in columns if c.startswith(('pm_', 'state_'))]
    result['missing_history_features'] = frame[state_cols].isna().sum(axis=1)
    fire_cols = [c for c in columns if c.startswith('fire_')]
    result['missing_fire_features'] = frame[fire_cols].isna().sum(axis=1)
    if eligible.any():
        p = predict(model, frame.loc[eligible])
        if not np.isfinite(p).all() or (p < 0).any():
            raise ValueError('Point model produced invalid predictions')
        result.loc[eligible, 'prediction'] = p
    result = add_intervals(result, calibration)
    result['operational_forecast_validated'] = False
    result['interval_coverage_guaranteed'] = False
    return result


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--bundle', type=Path, required=True, help='Trusted local interval experiment directory')
    parser.add_argument('--features', type=Path, required=True, help='Prepared v4 features, CSV or Parquet; no targets required')
    parser.add_argument('--output', type=Path, required=True, help='New output CSV or Parquet')
    args = parser.parse_args()
    if args.output.exists() or args.output.with_suffix('.json').exists():
        raise ValueError('Output already exists; choose a new filename')
    if args.output.suffix not in ('.csv', '.parquet'):
        raise ValueError('Output must be CSV or Parquet')
    bundle = load_bundle(args.bundle)
    data = (pd.read_csv(args.features, dtype={'sgg_code': str}) if args.features.suffix == '.csv'
            else pd.read_parquet(args.features))
    result = predict_frame(bundle, data)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.suffix == '.csv':
        result.to_csv(args.output, index=False, encoding='utf-8-sig')
    else:
        write_frame(args.output, result)
    summary = {'scope': SCOPE, 'rows': len(result), 'predicted_rows': int(result.prediction.notna().sum()),
               'input': fingerprint(args.features), 'bundle': fingerprint(args.bundle / 'freeze.json'),
               'output': fingerprint(args.output), 'deployment_approved': False,
               'feature_provenance': 'Caller-supplied prepared features; real-time availability not verified'}
    write_json(args.output.with_suffix('.json'), summary)
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
