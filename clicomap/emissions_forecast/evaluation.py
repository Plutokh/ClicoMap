"""Development-only selection, delayed residual calibration, and explicit gates."""
from __future__ import annotations

import math
import numpy as np
import pandas as pd

from .data import MODELS, month


def metrics(x: pd.DataFrame, prediction: str, observed: str) -> dict:
    x = x[np.isfinite(x[observed]) & np.isfinite(x[prediction])].copy()
    if x.empty:
        return dict(rows=0, units=0, months=0, mae=None, wape_pct=None, bias_pct=None)
    x['error'] = x[prediction]-x[observed]
    x['absolute'] = abs(x.error)
    total = float(x[observed].sum())
    return dict(rows=len(x), units=int(x.unit_id.nunique()), months=int(x.target_month.nunique()),
        mae=float(x.groupby('unit_id').absolute.mean().mean()),
        wape_pct=float(100*x.absolute.sum()/total) if total > 0 else None,
        bias_pct=float(100*x.error.sum()/total) if total > 0 else None)


def generation_scores(g: pd.DataFrame) -> pd.DataFrame:
    result = []
    for model, x in g.groupby('model'):
        unit_wape = [metrics(u, 'predicted_mwh', 'observed_mwh')['wape_pct'] for _, u in x.groupby('unit_id')]
        valid = [v for v in unit_wape if v is not None]
        result.append(dict(model=model, **metrics(x, 'predicted_mwh', 'observed_mwh'),
            macro_unit_generation_wape_pct=float(np.mean(valid)) if valid else None,
            units_with_defined_wape=len(valid)))
    return pd.DataFrame(result)


def select_generation(g: pd.DataFrame, p: dict):
    start, end = p['development_period'].split('/')
    x = g[g.target_month.between(start, end)].copy()
    key = ['unit_id', 'target_month', 'model']
    if x.empty or x.duplicated(key).any() or set(x.model) != set(MODELS):
        raise ValueError('Invalid development predictions')
    grouped = x.groupby(['unit_id', 'target_month'])
    if not grouped.size().eq(len(MODELS)).all() or not grouped.observed_mwh.nunique(dropna=False).eq(1).all():
        raise ValueError('Generation candidates must share targets')
    scores = generation_scores(x)
    if scores.macro_unit_generation_wape_pct.isna().any():
        raise ValueError('Undefined development selection metric')
    best = scores.assign(tie=scores.model.ne('recent_24')).sort_values(
        ['macro_unit_generation_wape_pct', 'tie', 'model']).iloc[0]
    return str(best.model), scores


def add_intervals(e: pd.DataFrame, p: dict) -> pd.DataFrame:
    result = []
    for _, x in e.groupby(['unit_id', 'pollutant', 'model'], sort=False):
        x = x.sort_values('target_month')
        for r in x.to_dict('records'):
            cutoff = str(month(r['issued_month'])-p['assumed_release_month_offset'])
            earliest = str(month(cutoff)-p['interval_window_months']+1)
            calibration = x[x.target_month.between(earliest, cutoff) & x.observed_t.notna() & x.uniform_t.gt(0)]
            count = calibration.target_month.nunique()
            row = {**r, 'calibration_months':int(count), 'calibration_end':cutoff,
                'lower_t':np.nan, 'upper_t':np.nan, 'interval_covered':np.nan}
            if count >= p['minimum_calibration_months']:
                residuals = np.sort((abs(calibration.predicted_t-calibration.observed_t)/calibration.uniform_t).to_numpy())
                rank = min(count, math.ceil((count+1)*p['interval_target_coverage']))
                radius = float(residuals[rank-1]*r['uniform_t'])
                row.update(lower_t=max(0., r['predicted_t']-radius), upper_t=r['predicted_t']+radius)
                if np.isfinite(r['observed_t']):
                    row['interval_covered'] = float(row['lower_t'] <= r['observed_t'] <= row['upper_t'])
            result.append(row)
    return pd.DataFrame(result)


def score_emissions(e: pd.DataFrame, selected: str, p: dict):
    start, end = p['diagnostic_period'].split('/')
    test = e[e.target_month.between(start, end)]
    compared, sensitivity, strata = [], [], []
    for pollutant in ['NOx', 'SOx']:
        x = test[test.pollutant.eq(pollutant) & test.model.eq(selected)]
        base = test[test.pollutant.eq(pollutant) & test.model.eq('recent_24')]
        if not x[['unit_id','target_month']].reset_index(drop=True).equals(base[['unit_id','target_month']].reset_index(drop=True)):
            raise ValueError('Emission comparison cohorts differ')
        for role, frame, col in [('selected_forecast', x, 'predicted_t'), ('actual_generation_diagnostic', x, 'conditional_t'),
                                  ('recent_generation_baseline', base, 'predicted_t'), ('uniform_mass_baseline', x, 'uniform_t')]:
            compared.append(dict(pollutant=pollutant, role=role, model=selected if role != 'recent_generation_baseline' else 'recent_24',
                                 **metrics(frame, col, 'observed_t')))
        for dim in ['target_month','unit_id']:
            for value in sorted(x[dim].unique()):
                remain = x[x[dim].ne(value)]
                sensitivity.append(dict(pollutant=pollutant, omitted_dimension=dim, omitted_value=value,
                    **metrics(remain, 'predicted_t', 'observed_t')))
        for dim in ['target_month','unit_id','input_outside_historical_load']:
            for value, group in x.groupby(dim):
                strata.append(dict(pollutant=pollutant, dimension=dim, value=str(value),
                    **metrics(group, 'predicted_t', 'observed_t')))
    return pd.DataFrame(compared), pd.DataFrame(sensitivity), pd.DataFrame(strata)


def release_gates(compared, e, ledger, selected, p):
    start, end = p['diagnostic_period'].split('/')
    n_targets = len(pd.period_range(start, end, freq='M'))*10
    result = []
    for species in ['NOx','SOx']:
        scores = compared[compared.pollutant.eq(species)].set_index('role')
        candidate = scores.loc['selected_forecast']
        best_baseline_mae = min(scores.loc['recent_generation_baseline','mae'], scores.loc['uniform_mass_baseline','mae'])
        improvement = 100*(1-candidate.mae/best_baseline_mae) if best_baseline_mae > 0 else None
        l = ledger[ledger.kind.eq(species) & ledger.target_month.between(start,end)]
        if len(l) != n_targets or l.duplicated(['unit_id','target_month']).any():
            raise ValueError('Incomplete forecast coverage ledger')
        scored_pct = 100*int(l.status.eq('scored').sum())/n_targets
        x = e[e.model.eq(selected) & e.pollutant.eq(species) & e.target_month.between(start,end)]
        covered = x[x.interval_covered.notna()]
        reasons = ['historical_publication_vintages_unverified', 'independent_validation_missing',
                   'interval_calibration_not_approved', 'shutdown_mass_not_validated']
        wape = float(candidate.wape_pct) if pd.notna(candidate.wape_pct) else None
        bias = float(candidate.bias_pct) if pd.notna(candidate.bias_pct) else None
        if wape is None or wape > p['pilot_wape_max_pct']: reasons.append('pilot_wape_limit')
        if wape is None or wape > p['production_wape_max_pct']: reasons.append('production_wape_limit')
        if bias is None or abs(bias) > p['maximum_absolute_bias_pct']: reasons.append('bias_limit')
        if improvement is None or improvement < p['minimum_mae_improvement_pct']: reasons.append('baseline_improvement_limit')
        if scored_pct < p['minimum_scored_coverage_pct']: reasons.append('scored_coverage_limit')
        result.append(dict(pollutant=species, diagnostic_wape_pct=wape,
            normalized_bias_pct=bias, mae_improvement_vs_better_baseline_pct=improvement,
            scored_coverage_pct=scored_pct, interval_rows=len(covered),
            interval_observed_coverage_pct=float(100*covered.interval_covered.mean()) if len(covered) else None,
            interval_mean_width_t=float((covered.upper_t-covered.lower_t).mean()) if len(covered) else None,
            pilot_approved=False, production_approved=False, reasons=reasons))
    return result
