"""Calendar-blocked hindcasts with pre-period inputs and a separate ex-post replay.

Source snapshots are current historical revisions, not vintage data that were
necessarily published at each origin. These are retrospective holdouts.
"""
from __future__ import annotations

import calendar
import numpy as np
import pandas as pd

BASE = 'annual_uniform'
MODELS = (BASE, 'previous_year_month', 'recent_three_months')
ACTIVITY = 'forecast_activity_intensity'
REPLAY = 'observed_activity_intensity'
GROUP = ['dataset_id', 'plant_id', 'unit_id', 'pollutant']


def forecast(history: pd.DataFrame, year: int) -> dict[str, np.ndarray]:
    """Predict all 12 months once on January 1; no target values are accepted."""
    if history.empty or history.month.max() >= f'{year}-01':
        raise ValueError('Forecast inputs must strictly precede the forecast origin')
    if history.duplicated('month').any():
        raise ValueError('Duplicate training month')
    if any(history[c].nunique() > 1 for c in GROUP if c in history):
        raise ValueError('Forecast history must describe one source series')
    previous = history.set_index('month').reindex([f'{year-1}-{m:02}' for m in range(1, 13)])
    recent = history[history.month >= f'{year-3}-01']
    if (previous.benchmark_eligible.isna().any() or not previous.benchmark_eligible.all()
            or int(recent.benchmark_eligible.sum()) < 24):
        raise ValueError('Need 12 complete prior months and 24 usable months in the last 36')
    mass = previous.emissions_t.to_numpy(dtype=float)
    if not np.isfinite(mass).all() or (mass <= 0).any():
        raise ValueError('Unresolved zeros/missing values cannot enter the primary benchmark')
    days = np.array([calendar.monthrange(year, m)[1] for m in range(1, 13)])
    previous_days = np.array([calendar.monthrange(year-1, m)[1] for m in range(1, 13)])
    predictions = {
        BASE: mass.sum() * days / (366 if calendar.isleap(year) else 365),
        'previous_year_month': mass / previous_days * days,
        'recent_three_months': mass[-3:].sum() / previous_days[-3:].sum() * days,
    }
    if previous.activity_status.eq('reported_positive').all():
        generation = previous.generation_mwh.to_numpy(dtype=float)
        if np.isfinite(generation).all() and (generation > 0).all():
            intensity = mass.sum() / generation.sum()
            predictions[ACTIVITY] = intensity * generation / previous_days * days
    return predictions


def score(actual, estimate) -> dict:
    a, p = np.asarray(actual, dtype=float), np.asarray(estimate, dtype=float)
    if a.shape != p.shape or not a.size or not np.isfinite(a).all() or not np.isfinite(p).all():
        raise ValueError('Finite aligned observations and estimates required')
    error = p - a
    return dict(n_months=len(a), mae_t=float(np.abs(error).mean()),
        rmse_t=float(np.sqrt(np.mean(error**2))), bias_t=float(error.mean()),
        observed_period_t=float(a.sum()), predicted_period_t=float(p.sum()),
        period_error_t=float(error.sum()))


def benchmark(panel: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """All series use the same provider-wide final calendar year as holdout.

Only complete positive reporting years enter the primary score. Every skipped
series/year is exported so selection on data availability remains visible.
"""
    predictions, metrics, exclusions = [], [], []
    if panel.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
    holdouts = {}
    for dataset, x in panel.groupby('dataset_id'):
        last = pd.Period(x.month.max(), freq='M')
        holdouts[dataset] = last.year if last.month == 12 else last.year - 1
    for key, frame in panel[panel.pollutant.isin(['NOx', 'SOx'])].groupby(GROUP, sort=True):
        identity = dict(zip(GROUP, key))
        frame = frame.sort_values('month')
        final_year = holdouts[key[0]]
        for year in range(int(frame.month.min()[:4]) + 2, final_year + 1):
            phase = 'final_holdout' if year == final_year else 'development'
            common = {**identity, 'year': year, 'phase': phase, 'origin': f'{year}-01-01'}
            history = frame[frame.month < f'{year}-01'].copy()
            target = frame.set_index('month').reindex([f'{year}-{m:02}' for m in range(1, 13)])
            try:
                estimates = forecast(history, year)
            except ValueError as exc:
                exclusions.append({**common, 'reason': str(exc)})
                continue
            if target.benchmark_eligible.isna().any() or not target.benchmark_eligible.all():
                exclusions.append({**common, 'reason': 'incomplete_or_unresolved_target_year',
                                   'usable_target_months': int(target.benchmark_eligible.fillna(False).sum())})
                continue
            actual = target.emissions_t.to_numpy(dtype=float)
            cohorts = {'emissions_only': {name: estimates[name] for name in MODELS}}
            if ACTIVITY in estimates:
                cohorts['generation_matched'] = estimates
                # Known test-period generation is isolated, never a forecast candidate.
                if target.activity_status.eq('reported_positive').all():
                    previous = history[history.month >= f'{year-1}-01']
                    intensity = previous.emissions_t.sum() / previous.generation_mwh.sum()
                    cohorts['ex_post_generation'] = {
                        BASE: estimates[BASE],
                        REPLAY: intensity * target.generation_mwh.to_numpy(dtype=float)}
            for cohort, models in cohorts.items():
                for model, estimate in models.items():
                    info = {**common, 'cohort': cohort, 'model': model,
                            'training_end': history.month.max(), 'policy_effect_validated': False}
                    metrics.append({**info, **score(actual, estimate)})
                    for i, month in enumerate(target.index):
                        predictions.append({**info, 'month': month, 'observed_t': actual[i],
                            'predicted_t': float(estimate[i]), 'residual_t': float(estimate[i]-actual[i]),
                            'source_sha256': target.iloc[i].source_sha256,
                            'source_row': int(target.iloc[i].source_row),
                            'information_set': 'observed_test_generation' if model == REPLAY else 'pre_origin_only'})
    return pd.DataFrame(predictions), pd.DataFrame(metrics), pd.DataFrame(exclusions)


def summarize_scores(metrics: pd.DataFrame) -> pd.DataFrame:
    if metrics.empty:
        return pd.DataFrame()
    rows = []
    by = ['dataset_id', 'cohort', 'pollutant', 'phase', 'model']
    for keys, x in metrics.groupby(by, sort=True):
        # Equal plant weights after averaging units and years within each plant.
        plants = x.groupby('plant_id')[['mae_t', 'bias_t', 'period_error_t']].mean()
        rows.append({**dict(zip(by, keys)), 'plant_count': len(plants),
            'series_count': len(x[['plant_id', 'unit_id']].drop_duplicates()), 'fold_count': len(x),
            'macro_plant_mae_t': float(plants.mae_t.mean()),
            'macro_plant_bias_t': float(plants.bias_t.mean()),
            'macro_plant_period_error_t': float(plants.period_error_t.mean())})
    return pd.DataFrame(rows)


def select_candidates(summary: pd.DataFrame) -> list[dict]:
    """Select on development only. Final errors never choose a different model."""
    decisions = []
    if summary.empty:
        return decisions
    for key, rows in summary[summary.cohort.ne('ex_post_generation')].groupby(
            ['dataset_id', 'cohort', 'pollutant'], sort=True):
        dev = rows[rows.phase.eq('development')]
        if dev.empty or not dev.model.eq(BASE).any():
            continue
        selected = dev.sort_values(['macro_plant_mae_t', 'model']).iloc[0]
        holdout = rows[rows.phase.eq('final_holdout')].set_index('model')
        decision = {**dict(zip(['dataset_id', 'cohort', 'pollutant'], key)),
            'selected_on_development': selected.model, 'selection_metric': 'macro_plant_mae_t',
            'development_mae_t': float(selected.macro_plant_mae_t),
            'policy_effect_validated': False, 'auto_promote': False,
            'status': 'no_final_holdout'}
        if selected.model in holdout.index and BASE in holdout.index:
            value, base = holdout.loc[selected.model], holdout.loc[BASE]
            decision.update(holdout_mae_t=float(value.macro_plant_mae_t),
                uniform_holdout_mae_t=float(base.macro_plant_mae_t),
                holdout_plant_count=int(value.plant_count),
                improvement_pct=(100 * (1 - value.macro_plant_mae_t / base.macro_plant_mae_t)
                                 if base.macro_plant_mae_t > 0 else None),
                status=('no_holdout_improvement' if value.macro_plant_mae_t >= base.macro_plant_mae_t
                        else 'improvement_limited_to_one_plant' if value.plant_count < 2
                        else 'candidate_needs_external_validation'))
        decisions.append(decision)
    return decisions


def activity_diagnostics(summary: pd.DataFrame) -> list[dict]:
    """Compare ex-post activity only on the identical observed-activity subset."""
    if summary.empty:
        return []
    subset = summary[(summary.cohort == 'ex_post_generation') & (summary.phase == 'final_holdout')]
    rows = []
    for (dataset, pollutant), x in subset.groupby(['dataset_id', 'pollutant']):
        x = x.set_index('model')
        if BASE in x.index and REPLAY in x.index:
            rows.append({'dataset_id': dataset, 'pollutant': pollutant,
                'paired_uniform_mae_t': float(x.loc[BASE].macro_plant_mae_t),
                'observed_generation_mae_t': float(x.loc[REPLAY].macro_plant_mae_t),
                'plant_count': int(x.loc[REPLAY].plant_count),
                'role': 'observed_generation_replay_not_prospective_or_policy_accuracy'})
    return rows
