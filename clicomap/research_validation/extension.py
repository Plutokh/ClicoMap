"""Locked monthly extension and paired diagnostics; no policy-effect promotion."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .accuracy import accuracy_table
from .operation_models import MODELS, MODES
from .operations import UNITS

KEY = ['plant_id', 'unit_id', 'month', 'pollutant']
BASE = 'operation_uniform'


def validate_protocol(p: dict) -> None:
    expected = dict(schema_version=1, protocol_id='taean-2025-monthly-extension-v1',
        selection_period='2020-01/2023-12', previous_diagnostic_period='2024-01/2024-12',
        extension_period='2025-01/2025-06',
        base_protocol_path='data/case_validation/operation_protocol.json', baseline=BASE,
        selection_metric='development_macro_plant_mae_t', tie_break='baseline_then_model_name',
        selection_locked_before_extension_evaluation=True,
        refit='monthly_rolling_origin_with_original_delay_and_hyperparameters',
        test_role='retrospective_extension_current_source_revision_not_prospective_test',
        uncertainty='leave_one_calendar_month_or_unit_out_sensitivity_not_confidence_interval',
        scope='west_taean_reported_units_1_to_10_positive_monthly_NOx_SOx',
        auto_promote=False, policy_effect_validated=False)
    if p != expected:
        raise ValueError('Unreviewed extension protocol')


def validate_predictions(x: pd.DataFrame) -> None:
    if x.empty:
        raise ValueError('No eligible extension predictions')
    if x[KEY + ['mode', 'model']].isna().any().any():
        raise ValueError('Missing prediction key')
    if x.duplicated(KEY + ['mode', 'model']).any():
        raise ValueError('Duplicate prediction')
    if set(x.model) != set(MODELS) or set(x['mode']) != set(MODES):
        raise ValueError('Incomplete model or mode set')
    if not x.plant_id.eq('taean').all() or not x.unit_id.isin(UNITS.values()).all():
        raise ValueError('Unreviewed plant or unit')
    if not x.pollutant.isin(['NOx', 'SOx']).all():
        raise ValueError('Unreviewed pollutant')
    a = x[['observed_t', 'predicted_t', 'input_generation_mwh', 'observed_generation_mwh']]
    if not np.isfinite(a.to_numpy(float)).all() or (a < 0).any().any() or x.observed_t.le(0).any():
        raise ValueError('Invalid mass or activity')
    groups = x.groupby(KEY, sort=False)
    if not groups.size().eq(len(MODELS)*len(MODES)).all():
        raise ValueError('Models must share identical paired cohorts')
    if not groups[['observed_t', 'observed_generation_mwh', 'observed_load_group']].nunique().eq(1).all().all():
        raise ValueError('Paired targets differ')
    expected_end = x.month.map(lambda m: str(pd.Period(m, freq='M') - 4))
    if not x.mass_training_end.eq(expected_end).all():
        raise ValueError('Training cutoff violates three-month delay')
    if not (pd.to_datetime(x.annual_assumed_available_from) <= pd.to_datetime(x.month)).all():
        raise ValueError('Annual feature used before assumed availability')
    if not x.annual_feature_age_months.between(1, 36).all():
        raise ValueError('Expired annual feature')


def lock_selection(predictions: pd.DataFrame, protocol: dict) -> tuple[list[dict], pd.DataFrame]:
    validate_protocol(protocol)
    start, end = protocol['selection_period'].split('/')
    # Explicit dates, never a caller-supplied phase label or 2024/2025 score.
    x = predictions[predictions.month.between(start, end)].copy()
    validate_predictions(x)
    scores = accuracy_table(x, ['mode', 'pollutant', 'model'])
    choices = []
    for (mode, pollutant), group in scores.groupby(['mode', 'pollutant']):
        best = group.assign(tie=group.model.ne(BASE)).sort_values(
            ['macro_plant_mae_t', 'tie', 'model']).iloc[0]
        choices.append(dict(mode=mode, pollutant=pollutant, model=best.model,
            development_mae_t=float(best.macro_plant_mae_t),
            development_observations=int(best.month_count), selection_start=start, selection_end=end))
    if len(choices) != 4:
        raise ValueError('Four mode/pollutant selections required')
    return choices, scores


def paired_rows(predictions: pd.DataFrame, choices: list[dict]) -> pd.DataFrame:
    validate_predictions(predictions)
    if len(choices) != 4 or {(c['mode'], c['pollutant']) for c in choices} != {
            (m, p) for m in MODES for p in ['NOx', 'SOx']}:
        raise ValueError('Invalid locked selections')
    parts = []
    for c in choices:
        if c['model'] not in MODELS:
            raise ValueError('Unknown selected model')
        x = predictions[predictions['mode'].eq(c['mode']) & predictions.pollutant.eq(c['pollutant'])]
        base = x[x.model.eq(BASE)].drop(columns='model').rename(columns={'predicted_t': 'baseline_t'})
        candidate = x[x.model.eq(c['model'])][KEY + ['predicted_t']].rename(columns={'predicted_t': 'candidate_t'})
        joined = base.merge(candidate, on=KEY, validate='one_to_one', how='outer', indicator=True)
        if not joined['_merge'].eq('both').all():
            raise ValueError('Unpaired selected comparison')
        joined = joined.drop(columns='_merge').assign(selected_model=c['model'])
        joined['baseline_absolute_error_t'] = abs(joined.baseline_t - joined.observed_t)
        joined['candidate_absolute_error_t'] = abs(joined.candidate_t - joined.observed_t)
        parts.append(joined)
    return pd.concat(parts, ignore_index=True)


def pair_metrics(x: pd.DataFrame) -> dict:
    if x.empty:
        raise ValueError('Empty paired metric')
    result = dict(observations=len(x), units=int(x.unit_id.nunique()), calendar_months=int(x.month.nunique()))
    for name in ['baseline', 'candidate']:
        error = x[f'{name}_t'] - x.observed_t
        v = x.assign(error=error, absolute=abs(error))
        macro = v.groupby(['plant_id', 'unit_id'])[['error', 'absolute']].mean().groupby('plant_id').mean().mean()
        result[name+'_mae_t'] = float(macro['absolute'])
        result[name+'_bias_t'] = float(macro['error'])
        result[name+'_wape_pct'] = float(100*abs(error).sum()/x.observed_t.sum())
    result['mae_change_t'] = result['candidate_mae_t'] - result['baseline_mae_t']
    result['mae_improvement_pct'] = (float(-100*result['mae_change_t']/result['baseline_mae_t'])
                                   if result['baseline_mae_t'] > 0 else None)
    return result


def diagnostics(pairs: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    comparisons, sensitivity = [], []
    for (mode, pollutant, model), x in pairs.groupby(['mode', 'pollutant', 'selected_model']):
        key = dict(mode=mode, pollutant=pollutant, selected_model=model)
        comparisons.append({**key, **pair_metrics(x), 'auto_promote': False, 'policy_effect_validated': False})
        # Correlated units/months are removed as groups, never pseudo-independent rows.
        # Ranges are robustness diagnostics, NOT confidence intervals or external validation.
        for dimension in ['month', 'unit_id']:
            if x[dimension].nunique() < 2:
                continue
            for value in sorted(x[dimension].unique()):
                sensitivity.append({**key, 'omitted_dimension': dimension, 'omitted_value': value,
                                    **pair_metrics(x[x[dimension].ne(value)])})
    return pd.DataFrame(comparisons), pd.DataFrame(sensitivity)


def coverage(predictions: pd.DataFrame, exclusions: pd.DataFrame, protocol: dict) -> pd.DataFrame:
    start, end = protocol['extension_period'].split('/')
    expected = pd.MultiIndex.from_product([['taean'], list(UNITS.values()),
        pd.period_range(start, end, freq='M').astype(str), ['NOx', 'SOx']], names=KEY).to_frame(index=False)
    accepted = predictions[KEY].drop_duplicates().assign(status='evaluated', reason='')
    excluded = exclusions[exclusions.month.between(start, end)].copy()
    excluded['status'] = 'excluded'
    actual = pd.concat([accepted, excluded[KEY + ['status', 'reason']]], ignore_index=True)
    if actual.duplicated(KEY).any():
        raise ValueError('Overlapping evaluation/exclusion records')
    result = expected.merge(actual, on=KEY, how='outer', validate='one_to_one', indicator=True)
    if not result['_merge'].eq('both').all() or result.status.isna().any():
        raise ValueError('Every target must have exactly one evaluation or exclusion')
    return result.drop(columns='_merge')
