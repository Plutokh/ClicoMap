"""Reproducible, fixed-specification evaluation of real PM/weather baselines.

All comparisons use the same scored rows. No tuning, clipping, imputation or
policy-effect calibration is performed on the held-out observations.
"""
from pathlib import Path
import importlib.metadata

import numpy as np
import pandas as pd

from .common import (WEATHER_COLUMNS, daily_dates, fingerprint, require_columns,
                     validate_keys, write_frame, write_json)
from .model import ForecastBaseline, scores


def seasonal_prediction(train, test):
    averages = train.assign(month=train.date.dt.month).groupby(['sgg_code', 'month']).pm25.mean()
    keys = pd.MultiIndex.from_arrays([test.sgg_code, test.date.dt.month], names=['sgg_code', 'month'])
    return pd.Series(averages.reindex(keys).to_numpy(), index=test.index)


def previous_day_observation(panel, test):
    """Exact previous calendar day, not previous available observation or backfill."""
    previous = panel[['sgg_code', 'date', 'pm25']].copy()
    if 'pm_eligible' in panel:
        previous.loc[~panel.pm_eligible, 'pm25'] = np.nan
    previous['date'] += pd.Timedelta(days=1)
    previous = previous.set_index(['sgg_code', 'date']).pm25
    keys = pd.MultiIndex.from_frame(test[['sgg_code', 'date']])
    return pd.Series(previous.reindex(keys).to_numpy(), index=test.index)


def paired_scores(test, reference):
    usable = np.isfinite(test[reference])
    subset = test.loc[usable]
    if subset.empty:
        return {'n': 0, 'model': None, 'reference': None}
    return {'n': len(subset), 'model': scores(subset.pm25, subset.prediction),
            'reference': scores(subset.pm25, subset[reference])}


def diagnostic_counts(prediction):
    return {name: int(prediction[name].sum()) for name in
            ['unseen_region', 'weather_out_of_range', 'negative_prediction', 'prediction_supported']}


def geographic_block(train, test, all_codes, edges=None, buffer_km=30):
    """Predefined capital-region block; buffer uses geometry, never PM outcomes."""
    held = {code for code in all_codes if str(code).startswith(('11', '28', '41'))}
    excluded = set(held)
    if edges is not None:
        near = edges[edges.source_sgg.isin(held) & edges.distance_km.lt(buffer_km)]
        excluded.update(near.receptor_sgg)
    return (train[~train.sgg_code.isin(excluded)].copy(), test[test.sgg_code.isin(held)].copy(),
            {'name': 'capital_region', 'prefixes': ['11', '28', '41'],
             'buffer_km': buffer_km if edges is not None else None,
             'buffer_rule': 'district centroid distance to any held-out district, not polygon-edge distance',
             'held_out_codes': sorted(held), 'buffer_excluded_codes': sorted(excluded - held)})


def stratified_scores(test):
    rows = []
    for dimension in ['sgg_code', 'season', 'month', 'concentration_group', 'training_coverage_group']:
        for value, group in test.groupby(dimension, sort=True):
            comparison = paired_scores(group, 'seasonal_baseline')
            rows.append({'dimension': dimension, 'group': str(value),
                         **scores(group.pm25, group.prediction),
                         'seasonal_comparison': comparison,
                         'diagnostics': diagnostic_counts(group)})
    return rows


def evaluate_baseline(path, test_year, directory):
    path, directory = Path(path), Path(directory)
    if not path.exists():
        raise ValueError('No real joined panel. Run weather ingestion and panel first.')
    panel = pd.read_parquet(path)
    validate_keys(panel)
    require_columns(panel, ['training_eligible', 'pm25', *WEATHER_COLUMNS])
    if panel.training_eligible.dtype != bool or panel.training_eligible.isna().any():
        raise ValueError('training_eligible must contain nonmissing booleans')
    panel['date'] = daily_dates(panel.date)
    eligible = panel.loc[panel.training_eligible].sort_values(['date', 'sgg_code']).reset_index(drop=True)
    train = eligible[eligible.date.dt.year < test_year].copy()
    test = eligible[eligible.date.dt.year == test_year].copy()
    if train.empty or test.empty or train.date.nunique() < 365:
        raise ValueError('Need >=1 year training and a nonempty held-out test year')
    if 'is_real' in eligible and not eligible.is_real.eq(True).all():
        raise ValueError('Eligible rows must be real observations')
    if not np.isfinite(test.pm25).all() or test.pm25.lt(0).any():
        raise ValueError('Invalid held-out PM observations')

    # Fixed OLS specification, no selection based on final-year scores.
    model = ForecastBaseline().fit(train)
    for col, values in model.predict_diagnostics(test, allow_unseen=True).items():
        test[col] = values
    test['seasonal_baseline'] = seasonal_prediction(train, test)
    seasonal = paired_scores(test, 'seasonal_baseline')
    if seasonal['n'] == 0:
        raise ValueError('No comparable seasonal-baseline test records')
    calendar = ForecastBaseline(weather_columns=[]).fit(train)
    test['calendar_only_baseline'] = calendar.predict_diagnostics(test, allow_unseen=True).prediction
    test['previous_day_pm25'] = previous_day_observation(panel, test)
    comparisons = {col: paired_scores(test, col) for col in
                   ['seasonal_baseline', 'calendar_only_baseline', 'previous_day_pm25']}

    prior = panel[panel.date.dt.year < test_year]
    coverage = prior.groupby('sgg_code').training_eligible.mean()
    test['training_coverage_group'] = np.where(test.sgg_code.map(coverage).fillna(0).lt(.8), 'below_80pct', 'at_least_80pct')
    test['month'] = test.date.dt.month
    test['season'] = test.month.map({12:'winter',1:'winter',2:'winter',3:'spring',4:'spring',5:'spring',
                                    6:'summer',7:'summer',8:'summer',9:'autumn',10:'autumn',11:'autumn'})
    high_threshold = float(train.pm25.quantile(.9))
    test['concentration_group'] = np.where(test.pm25.ge(high_threshold), 'at_or_above_train_p90', 'below_train_p90')
    report = {
        'schema_version': 2, 'data': fingerprint(path), 'created_at': pd.Timestamp.now(tz='UTC').isoformat(),
        'train_start': str(train.date.min().date()), 'train_end': str(train.date.max().date()),
        'train_rows': len(train), 'train_regions': int(train.sgg_code.nunique()),
        'test_year': test_year, 'test_rows': len(test), 'test_regions': int(test.sgg_code.nunique()),
        'excluded_rows': int((~panel.training_eligible).sum()),
        'temporal_test': seasonal['model'], 'seasonal_reference': seasonal['reference'],
        'all_test_rows': scores(test.pm25, test.prediction), 'comparisons': comparisons,
        'unseen_region_rows': int(test.unseen_region.sum()), 'diagnostics': diagnostic_counts(test),
        'high_concentration_threshold': {'method': 'training PM 90th percentile', 'ug_m3': high_threshold},
        'interpretation': 'Weather-conditioned hindcast, not an ex-ante weather forecast',
        'policy_effect_validated': False, 'deployment_approved': False,
        'scoring': 'Raw OLS predictions, including negatives and weather-range extrapolations; no clipping or selective exclusion',
        'previous_day_reference': 'Exact preceding KST day observation, when available; retrospective diagnostic, not proof of real-time availability',
        'spatial_holdout_note': 'Legacy every-fifth-code split is a dispersed diagnostic, not independent geographic blocking',
        'rolling_origin': [],
        'limitations': [
            'Station-mean PM outcome and fixed-boundary area-mean ERA5 weather have different spatial support',
            'Reanalysis weather is known retrospectively, not necessarily at a forecast issuance time',
            'Weather and calendar coefficients are associations, not emission-to-PM or causal policy sensitivities',
            'Marginal min/max weather flags do not establish multivariate validity; unseen regions use a global intercept',
            'No calibrated prediction intervals or causal identification; regional/time dependence remains',
            'A single predefined geographic block does not validate transfer to all unobserved regions'],
    }
    for year in (test_year - 2, test_year - 1):
        earlier = eligible[eligible.date.dt.year < year]
        hold = eligible[eligible.date.dt.year == year].copy()
        if earlier.date.nunique() < 365 or hold.empty:
            continue
        fitted = ForecastBaseline().fit(earlier)
        for col, values in fitted.predict_diagnostics(hold, allow_unseen=True).items():
            hold[col] = values
        hold['seasonal_baseline'] = seasonal_prediction(earlier, hold)
        report['rolling_origin'].append({'year': year, 'train_end': str(earlier.date.max().date()),
                                         'train_rows': len(earlier), 'test_rows': len(hold),
                                         'comparison': paired_scores(hold, 'seasonal_baseline'),
                                         'diagnostics': diagnostic_counts(hold)})
    codes = sorted(train.sgg_code.unique())
    holdout = set(codes[::5])
    geo_train, geo_test = train[~train.sgg_code.isin(holdout)], test[test.sgg_code.isin(holdout)]
    if not geo_test.empty and geo_train.sgg_code.nunique() >= 2:
        fitted = ForecastBaseline().fit(geo_train)
        predicted = fitted.predict_diagnostics(geo_test, allow_unseen=True)
        report['spatial_temporal_holdout'] = scores(geo_test.pm25, predicted.prediction)
    edge_path = path.parent / 'spatial_edges.parquet'
    edges = pd.read_parquet(edge_path) if edge_path.exists() else None
    block_train, block_test, block = geographic_block(train, test, panel.sgg_code.unique(), edges)
    if block_train.sgg_code.nunique() >= 2 and not block_test.empty:
        fitted = ForecastBaseline().fit(block_train)
        predictions = fitted.predict_diagnostics(block_test, allow_unseen=True)
        block.update(train_rows=len(block_train), test_rows=len(block_test),
                     scores=scores(block_test.pm25, predictions.prediction), diagnostics=diagnostic_counts(predictions))
        if edge_path.exists():
            block['edges'] = fingerprint(edge_path)
    else:
        block['not_evaluated'] = 'Insufficient regions outside the block or no held-out observations'
    report['geographic_block_holdout'] = block
    report['beats_seasonal'] = report['temporal_test']['rmse'] < report['seasonal_reference']['rmse']
    report['versions'] = {name: importlib.metadata.version(name) for name in ['numpy','pandas','statsmodels','scipy','pyarrow']}
    report['code'] = [fingerprint(Path(__file__).with_name(name)) for name in
                      ['model.py','baseline_validation.py','inputs.py','common.py']]
    details = stratified_scores(test)
    # Saved JSON must reproduce in-memory outputs before publishing the evaluation.
    restored = ForecastBaseline.from_artifact(model.artifact())
    np.testing.assert_allclose(restored.predict_diagnostics(test, allow_unseen=True).prediction,
                               test.prediction, rtol=1e-12, atol=1e-12)
    report['artifact_roundtrip_verified'] = True
    write_json(directory / 'model.json', model.artifact())
    write_json(directory / 'validation.json', report)
    write_json(directory / 'validation_by_group.json', details)
    keep = ['sgg_code','date','pm25','prediction','seasonal_baseline','calendar_only_baseline','previous_day_pm25',
            'unseen_region','weather_out_of_range','negative_prediction','prediction_supported',
            'season','month','concentration_group','training_coverage_group']
    write_frame(directory / 'test_predictions.parquet', test[keep])
    return report
