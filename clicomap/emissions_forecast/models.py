"""Predict next-month generation first; use the same emission rate for every arm."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from clicomap.research_validation.operations import UNITS
from .data import available, month, MODELS


def generation_panel(x: pd.DataFrame) -> pd.DataFrame:
    return x.drop_duplicates(['unit_id', 'month']).copy()


def context(g: pd.DataFrame, unit: str, target: str, p: dict) -> dict | None:
    issued = str(month(target)-1)
    cutoff = str(month(issued)-p['assumed_release_month_offset'])
    h = available(g[g.unit_id.eq(unit)], issued)
    h = h[h.activity_status.isin(['reported_positive', 'reported_zero']) & h.capacity_mw.gt(0)]
    h = h[h.month.ge(str(month(cutoff)-35))].sort_values('month')
    if len(h) < p['minimum_unit_months'] or h.empty or h.month.max() != cutoff:
        return None
    capacity = float(h.iloc[-1].capacity_mw)
    h = h[h.capacity_mw.eq(capacity)]
    if len(h) < p['minimum_unit_months']:
        return None
    load = h.set_index('month').generation_mwh / (capacity*24*h.set_index('month').days)
    recent24 = h[h.month.ge(str(month(cutoff)-23))]
    if len(recent24) < p['minimum_unit_months']:
        return None
    recent3 = load[load.index >= str(month(cutoff)-2)]
    seasonal = load[[month(s).month == month(target).month for s in load.index]]
    if len(recent3) < 3 or seasonal.empty:
        return None
    lastyear = load.get(str(month(target)-12), np.nan)
    if not np.isfinite(lastyear):
        return None
    angle = 2*np.pi*month(target).month/12
    features = [float(load.iloc[-1]), float(recent3.mean()), float(load.mean()),
                float(lastyear), float((load > 0).mean()), np.sin(angle), np.cos(angle), capacity/1000]
    features += [float(unit == u) for u in UNITS.values()]
    return dict(unit_id=unit, target_month=target, issued_month=issued, training_end=cutoff,
        capacity_mw=capacity, hours=month(target).days_in_month*24, features=features,
        recent_24=float(recent24.generation_mwh.sum()/(capacity*24*recent24.days.sum())),
        recent_3=float(recent3.mean()), seasonal_3=float(seasonal.mean()), history_rows=len(h))


def training_cases(g: pd.DataFrame, p: dict) -> list[dict]:
    cases = []
    for r in g.to_dict('records'):
        if r['activity_status'] not in ['reported_positive', 'reported_zero'] or r['capacity_mw'] <= 0:
            continue
        c = context(g, r['unit_id'], r['month'], p)
        if c is not None and c['capacity_mw'] == r['capacity_mw']:
            c['observed_load'] = r['generation_mwh']/(r['capacity_mw']*r['days']*24)
            c['label_available_from'] = r['assumed_available_from']
            cases.append(c)
    return cases


def fit_state_tree(cases: list[dict], issued: str, p: dict):
    cutoff = month(issued)-p['assumed_release_month_offset']
    rows = [c for c in cases if c['label_available_from'] <= issued and
            c['target_month'] >= str(cutoff-p['training_window_months']+1)]
    positive = [r for r in rows if r['observed_load'] > 0]
    if len(rows) < p['minimum_tree_rows'] or len(positive) < p['minimum_tree_rows']//2:
        return None
    opts = dict(max_iter=60, max_leaf_nodes=7, min_samples_leaf=20,
                l2_regularization=10., learning_rate=.05, early_stopping=False, random_state=42)
    features = np.asarray([r['features'] for r in rows])
    labels = np.asarray([r['observed_load'] > 0 for r in rows], dtype=int)
    probability = float(labels[0]) if len(np.unique(labels)) == 1 else None
    classifier = None
    with threadpool_limits(limits=1):
        if probability is None:
            classifier = HistGradientBoostingClassifier(**opts).fit(features, labels)
        regressor = HistGradientBoostingRegressor(**opts).fit(
            np.asarray([r['features'] for r in positive]), np.asarray([r['observed_load'] for r in positive]))
    return classifier, probability, regressor


def generation_predictions(c: dict, tree) -> dict:
    if tree is None:
        return {}
    classifier, probability, regressor = tree
    feature = np.asarray([c['features']])
    with threadpool_limits(limits=1):
        prob = float(classifier.predict_proba(feature)[0, 1]) if classifier is not None else probability
        positive_load = float(np.clip(regressor.predict(feature)[0], 0, 1))
    fractions = {k: c[k] for k in MODELS if k != 'state_tree'}
    fractions['state_tree'] = prob*positive_load
    return {name: float(np.clip(value, 0, 1)*c['capacity_mw']*c['hours']) for name, value in fractions.items()}


def mass_context(x: pd.DataFrame, c: dict, pollutant: str, p: dict) -> dict | None:
    h = available(x[x.unit_id.eq(c['unit_id']) & x.pollutant.eq(pollutant)], c['issued_month'])
    h = h[h.month.ge(str(month(c['training_end'])-p['mass_window_months']+1))]
    h = h[h.mass_status.eq('reported_positive') & h.activity_status.eq('reported_positive') &
          h.capacity_mw.eq(c['capacity_mw']) & h.load_fraction.between(.01, 1)]
    if len(h) < p['minimum_unit_months']:
        return None
    return dict(rate_t_per_mwh=float(h.emissions_t.sum()/h.generation_mwh.sum()),
        uniform_t=float(h.emissions_t.sum()/h.days.sum()*c['hours']/24),
        min_load=float(h.load_fraction.min()), max_load=float(h.load_fraction.max()),
        mass_history_rows=len(h))


def run_months(x: pd.DataFrame, cases: list[dict], targets, p: dict):
    g = generation_panel(x)
    generation, emissions, ledger = [], [], []
    for target in targets:
        issued = str(month(target)-1)
        tree = fit_state_tree(cases, issued, p)
        for unit in UNITS.values():
            key = dict(unit_id=unit, target_month=target, issued_month=issued)
            c = context(g, unit, target, p)
            reason = 'insufficient_available_activity' if c is None else 'insufficient_pooled_history' if tree is None else ''
            actual = g[g.unit_id.eq(unit) & g.month.eq(target)]
            if reason:
                ledger.append({**key, 'kind':'generation', 'status':'not_predicted', 'reason':reason})
                for pollutant in ['NOx', 'SOx']:
                    ledger.append({**key, 'kind':pollutant, 'status':'not_predicted', 'reason':reason})
                continue
            predictions = generation_predictions(c, tree)
            observed = (float(actual.iloc[0].generation_mwh) if len(actual) == 1 and
                actual.iloc[0].activity_status in ['reported_positive', 'reported_zero'] else np.nan)
            meta = {**key, 'capacity_mw':c['capacity_mw'], 'training_end':c['training_end']}
            for model, value in predictions.items():
                generation.append({**meta, 'model':model, 'predicted_mwh':value, 'observed_mwh':observed})
            ledger.append({**key, 'kind':'generation', 'status':'scored' if np.isfinite(observed) else 'unscored',
                           'reason':'' if np.isfinite(observed) else 'missing_or_invalid_target_activity'})
            for pollutant in ['NOx', 'SOx']:
                m = mass_context(x, c, pollutant, p)
                target_rows = x[x.unit_id.eq(unit) & x.month.eq(target) & x.pollutant.eq(pollutant)]
                eligible = (len(target_rows) == 1 and target_rows.iloc[0].mass_status == 'reported_positive' and
                    target_rows.iloc[0].activity_status == 'reported_positive' and
                    .01 <= target_rows.iloc[0].load_fraction <= 1 and target_rows.iloc[0].capacity_mw == c['capacity_mw'])
                if m is None:
                    ledger.append({**key, 'kind':pollutant, 'status':'not_predicted', 'reason':'insufficient_positive_mass_history'})
                    continue
                observed_t = float(target_rows.iloc[0].emissions_t) if eligible else np.nan
                conditional_t = m['rate_t_per_mwh']*observed if eligible else np.nan
                for model, value in predictions.items():
                    emissions.append({**meta, 'pollutant':pollutant, 'model':model,
                        'generation_mwh':value, 'predicted_t':value*m['rate_t_per_mwh'],
                        'observed_t':observed_t, 'conditional_t':conditional_t, **m,
                        'generation_error_component_t':value*m['rate_t_per_mwh']-conditional_t,
                        'intensity_error_component_t':conditional_t-observed_t,
                        'input_outside_historical_load':not m['min_load'] <= value/(c['capacity_mw']*c['hours']) <= m['max_load']})
                ledger.append({**key, 'kind':pollutant, 'status':'scored' if eligible else 'unscored',
                    'reason':'' if eligible else 'target_mass_or_load_not_eligible'})
    return pd.DataFrame(generation), pd.DataFrame(emissions), pd.DataFrame(ledger)
