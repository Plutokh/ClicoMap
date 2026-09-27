"""Inspectable error magnitudes; no invented overall accuracy or causal grade."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .activity import ROLLING_BASE


def accuracy_table(predictions: pd.DataFrame, groups: list[str]) -> pd.DataFrame:
    if predictions.empty:
        return pd.DataFrame()
    rows = []
    for key, x in predictions.groupby(groups, sort=True):
        if len(groups) == 1:
            key = (key,) if not isinstance(key, tuple) else key
        a, p = x.observed_t.to_numpy(float), x.predicted_t.to_numpy(float)
        if not np.isfinite(a).all() or not np.isfinite(p).all() or (a <= 0).any():
            raise ValueError('Accuracy scores require finite positive reported observations')
        if x.duplicated(['plant_id', 'unit_id', 'month']).any():
            raise ValueError('Duplicate prediction observation in accuracy group')
        absolute = np.abs(p-a)
        # Same within-unit then within-plant weighting as the annual benchmark.
        values = x.assign(absolute_error=absolute, error=p-a)
        units = values.groupby(['plant_id', 'unit_id'])[['absolute_error', 'error']].mean()
        plants = units.groupby('plant_id').mean()
        rows.append({**dict(zip(groups, key)), 'plant_count': len(plants), 'unit_count': len(units),
            'month_count': len(x), 'first_month': x.month.min(), 'last_month': x.month.max(),
            'macro_plant_mae_t': float(plants.absolute_error.mean()),
            'macro_plant_bias_t': float(plants.error.mean()),
            'observed_sum_t': float(a.sum()), 'absolute_error_sum_t': float(absolute.sum()),
            'wape_pct': float(100*absolute.sum()/a.sum()),
            'within_20pct_months': int((absolute <= .2*a).sum()),
            'within_20pct_rate': float(100*(absolute <= .2*a).mean()),
            'p90_absolute_error_t': float(np.quantile(absolute, .9)),
            'policy_effect_validated': False})
    return pd.DataFrame(rows)


def original_accuracy(predictions: pd.DataFrame) -> pd.DataFrame:
    if predictions.empty:
        return pd.DataFrame()
    selected = predictions[(predictions.phase == 'final_holdout') &
                           (predictions.cohort == 'emissions_only') & (predictions.model == 'annual_uniform')]
    return accuracy_table(selected, ['dataset_id', 'pollutant', 'model'])


def rolling_accuracy(predictions: pd.DataFrame) -> pd.DataFrame:
    return accuracy_table(predictions, ['dataset_id', 'pollutant', 'mass_delay_months',
                                       'activity_delay_days', 'phase', 'model'])


def rolling_decisions(scores: pd.DataFrame, protocol: dict) -> list[dict]:
    if scores.empty:
        return []
    results = []
    group = ['dataset_id', 'pollutant', 'mass_delay_months', 'activity_delay_days']
    for key, x in scores.groupby(group, sort=True):
        development = x[x.phase == 'development']
        test = x[x.phase == 'retrospective_test'].set_index('model')
        if development.empty or ROLLING_BASE not in set(development.model):
            continue
        # Prefer the baseline on exact ties. Never select using final test scores.
        development = development.assign(tie=development.model.ne(ROLLING_BASE).astype(int))
        best = development.sort_values(['macro_plant_mae_t', 'tie', 'model']).iloc[0]
        d = {**dict(zip(group, key)), 'selected_on_development': best.model,
            'development_mae_t': float(best.macro_plant_mae_t),
            'main_scenario': key[2] == protocol['main_mass_delay_months'] and key[3] == protocol['main_activity_delay_days'],
            'evaluation_role': 'reused_retrospective_test', 'status': 'no_test_observations',
            'auto_promote': False, 'policy_effect_validated': False}
        if best.model in test.index and ROLLING_BASE in test.index:
            base, candidate = test.loc[ROLLING_BASE], test.loc[best.model]
            d.update(baseline_mae_t=float(base.macro_plant_mae_t),
                candidate_mae_t=float(candidate.macro_plant_mae_t),
                baseline_wape_pct=float(base.wape_pct), candidate_wape_pct=float(candidate.wape_pct),
                within_20pct_rate=float(candidate.within_20pct_rate),
                month_count=int(candidate.month_count), unit_count=int(candidate.unit_count),
                plant_count=int(candidate.plant_count),
                improvement_pct=float(100*(1-candidate.macro_plant_mae_t/base.macro_plant_mae_t))
                    if base.macro_plant_mae_t > 0 else None,
                status='limited_retrospective_improvement' if candidate.macro_plant_mae_t < base.macro_plant_mae_t
                       else 'no_improvement')
        results.append(d)
    return results
