"""Fixed, chronological operating-model experiment, isolated from product defaults."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from .accuracy import accuracy_table
from .operations import annual_features, UNITS

MODELS = ['operation_uniform', 'operation_intensity', 'operation_load_bin',
          'operation_tree_load', 'operation_tree_fuel']
MODES = ['past_activity_forecast', 'observed_activity_reconstruction']


def validate_operation_protocol(p: dict):
    constants = dict(schema_version=1, mass_delay_months=3, annual_delay_months=6,
        maximum_annual_age_months=36, training_window_months=60, baseline_window_months=24,
        minimum_unit_history=12, minimum_pooled_history=60, minimum_load_fraction=.01,
        annual_generation_tolerance_mwh=10., annual_capacity_factor_tolerance_pp=.1,
        load_bins=[0., .25, .5, .75, 1.01], bin_prior_months=6,
        candidate_models=MODELS, modes=MODES, auto_promote=False, policy_effect_validated=False,
        selection_metric='development_macro_plant_mae_t',
        availability='assumed_delay_scenarios_not_verified_vintages',
        test_role='reused_historical_data_not_fresh_independent_test',
        scope='west_taean_reported_units_1_to_10_positive_monthly_NOx_SOx',
        tree_parameters=dict(max_iter=100, max_leaf_nodes=7, min_samples_leaf=20,
            l2_regularization=10., learning_rate=.05, early_stopping=False, random_state=42))
    for k, v in constants.items():
        if p.get(k) != v:
            raise ValueError(f'Unsupported operating protocol setting: {k}')
    start, end = p['target_period'].split('/')
    months = pd.period_range(start, end, freq='M')
    if str(months[0]) != start or str(months[-1]) != end or int(end[:4]) != p['test_year'] or int(start[:4]) >= p['test_year']:
        raise ValueError('Invalid operation development/test period')


def usable_months(monthly: pd.DataFrame, p: dict) -> pd.DataFrame:
    x = monthly.copy()
    if x.duplicated(['company', 'plant_id', 'unit_id', 'month', 'pollutant']).any():
        raise ValueError('Duplicate operating observation')
    if not x.company.eq('west').all() or not x.plant_id.eq('taean').all():
        raise ValueError('Unreviewed operating model scope')
    x['usable'] = (x.mass_status.eq('reported_positive') & x.activity_status.eq('reported_positive') &
        x.load_fraction.between(p['minimum_load_fraction'], 1.) & x.emissions_t.gt(0))
    return x


def feature_rows(monthly: pd.DataFrame, audit: pd.DataFrame, p: dict) -> pd.DataFrame:
    rows = []
    for r in monthly[monthly.usable].to_dict('records'):
        a = annual_features(audit, r['unit_id'], r['month'], p)
        if a is not None and a['annual_capacity_mw'] == r['capacity_mw']:
            rows.append({**r, **a})
    return pd.DataFrame(rows)


def design(x: pd.DataFrame, with_fuel: bool) -> np.ndarray:
    """Identical load-only / enriched model except two reviewed annual features."""
    month = x.month.str[5:7].astype(int).to_numpy()
    values = [x.load_fraction.to_numpy(), x.capacity_mw.to_numpy()/1000,
              np.sin(2*np.pi*month/12), np.cos(2*np.pi*month/12)]
    values += [x.unit_id.eq(unit).to_numpy(float) for unit in UNITS.values()]
    if with_fuel:
        values += [x.fuel_t_per_mwh.to_numpy(), x.efficiency_pct.to_numpy()/100]
    result = np.column_stack(values).astype(float)
    if not np.isfinite(result).all(): raise ValueError('Nonfinite model feature')
    return result


def bin_intensity(history: pd.DataFrame, load: float, base: float, prior_generation: float, p: dict) -> float:
    edges = p['load_bins'][1:-1]
    band = np.searchsorted(edges, load, side='right')
    selected = history[np.searchsorted(edges, history.load_fraction.to_numpy(), side='right') == band]
    # Six typical months of the recent unit intensity stabilise sparse load bins.
    weight = p['bin_prior_months'] * prior_generation
    return float((selected.emissions_t.sum()+base*weight)/(selected.generation_mwh.sum()+weight))


def evaluate_operations(monthly: pd.DataFrame, audit: pd.DataFrame, p: dict):
    validate_operation_protocol(p)
    x = usable_months(monthly, p)
    features = feature_rows(x, audit, p)
    predictions, excluded = [], []
    start, end = p['target_period'].split('/')
    with threadpool_limits(limits=1):
        for month in pd.period_range(start, end, freq='M').astype(str):
            origin = pd.Period(month, freq='M')
            cutoff = str(origin - 1 - p['mass_delay_months'])
            train_start = str(pd.Period(cutoff, freq='M') - p['training_window_months'] + 1)
            baseline_start = str(pd.Period(cutoff, freq='M') - p['baseline_window_months'] + 1)
            for pollutant in ['NOx', 'SOx']:
                pool = features[(features.month >= train_start) & (features.month <= cutoff) &
                                features.pollutant.eq(pollutant)] if not features.empty else features
                trees = {}
                if len(pool) >= p['minimum_pooled_history']:
                    y = np.log(pool.emissions_t.to_numpy()/pool.generation_mwh.to_numpy())
                    for fuel in [False, True]:
                        model = HistGradientBoostingRegressor(**p['tree_parameters'])
                        model.fit(design(pool, fuel), y)
                        trees[fuel] = model
                history_all = x[x.usable & x.pollutant.eq(pollutant) & x.month.between(train_start, cutoff)]
                for unit in UNITS.values():
                    key = dict(plant_id='taean', unit_id=unit, month=month, pollutant=pollutant)
                    target = x[x.unit_id.eq(unit) & x.month.eq(month) & x.pollutant.eq(pollutant)]
                    history = history_all[history_all.unit_id.eq(unit)]
                    recent = history[history.month >= baseline_start]
                    annual = annual_features(audit, unit, month, p)
                    reason = None
                    if len(target) != 1: reason = 'missing_target_record'
                    elif not bool(target.iloc[0].usable): reason = 'target_mass_or_load_not_eligible'
                    elif annual is None: reason = 'no_available_reconciled_annual_features'
                    elif target.iloc[0].capacity_mw != annual['annual_capacity_mw']: reason = 'capacity_changed_or_unconfirmed'
                    elif len(recent) < p['minimum_unit_history']: reason = 'insufficient_available_unit_history'
                    elif len(pool) < p['minimum_pooled_history'] or not pool.unit_id.eq(unit).any(): reason = 'insufficient_available_pooled_history'
                    if reason:
                        excluded.append({**key, 'reason': reason})
                        continue
                    target = target.iloc[0]
                    days = origin.days_in_month
                    rate = float(recent.emissions_t.sum()/recent.generation_mwh.sum())
                    uniform = float(recent.emissions_t.sum()/recent.days.sum()*days)
                    capacity = annual['annual_capacity_mw']
                    predicted_generation = min(float(recent.generation_mwh.sum()/recent.days.sum()*days), capacity*24*days)
                    for mode in MODES:
                        generation = predicted_generation if mode == 'past_activity_forecast' else float(target.generation_mwh)
                        load = generation/(capacity*24*days)
                        feature = pd.DataFrame([dict(unit_id=unit, month=month, capacity_mw=capacity,
                            load_fraction=load, **annual)])
                        forecasts = {'operation_uniform': uniform, 'operation_intensity': rate*generation,
                            'operation_load_bin': bin_intensity(history, load, rate, float(recent.generation_mwh.mean()), p)*generation}
                        for fuel, model in trees.items():
                            forecasts['operation_tree_fuel' if fuel else 'operation_tree_load'] = float(np.exp(model.predict(design(feature, fuel))[0])*generation)
                        for name, value in forecasts.items():
                            if not np.isfinite(value) or value < 0: raise ValueError('Invalid operating prediction')
                            predictions.append({**key, 'dataset_id': 'west', 'model': name, 'mode': mode,
                                'phase': 'retrospective_test' if origin.year == p['test_year'] else 'development',
                                'observed_t': float(target.emissions_t), 'predicted_t': value,
                                'input_generation_mwh': generation, 'observed_generation_mwh': float(target.generation_mwh),
                                'input_load_fraction': load, 'observed_load_fraction': float(target.load_fraction),
                                'observed_load_group': 'low_monthly_average' if target.load_fraction < .25 else 'higher_monthly_average',
                                'mass_training_end': cutoff, 'unit_history_months': len(recent), 'pooled_training_months': len(pool),
                                'training_source_sha256': target.source_sha256, 'target_source_row': int(target.source_row),
                                **annual, 'availability_verified': False, 'policy_effect_validated': False})
    result = pd.DataFrame(predictions)
    scores = accuracy_table(result, ['mode', 'pollutant', 'phase', 'model'])
    by_load = accuracy_table(result, ['mode', 'pollutant', 'phase', 'observed_load_group', 'model'])
    return result, pd.DataFrame(excluded), scores, by_load


def operation_decisions(scores: pd.DataFrame) -> list[dict]:
    if scores.empty: return []
    rows = []
    for (mode, pollutant), x in scores.groupby(['mode', 'pollutant']):
        dev = x[x.phase.eq('development')].copy()
        if dev.empty: continue
        dev['tie'] = dev.model.ne('operation_uniform').astype(int)
        best = dev.sort_values(['macro_plant_mae_t', 'tie', 'model']).iloc[0]
        test = x[x.phase.eq('retrospective_test')].set_index('model')
        row = dict(mode=mode, pollutant=pollutant, selected_on_development=best.model,
            development_mae_t=float(best.macro_plant_mae_t), status='no_test_observations',
            auto_promote=False, policy_effect_validated=False)
        if best.model in test.index and 'operation_uniform' in test.index:
            base, candidate = test.loc['operation_uniform'], test.loc[best.model]
            row.update(baseline_mae_t=float(base.macro_plant_mae_t), candidate_mae_t=float(candidate.macro_plant_mae_t),
                baseline_wape_pct=float(base.wape_pct), candidate_wape_pct=float(candidate.wape_pct),
                unit_count=int(candidate.unit_count), month_count=int(candidate.month_count),
                first_month=candidate.first_month, last_month=candidate.last_month,
                improvement_pct=float(100*(1-candidate.macro_plant_mae_t/base.macro_plant_mae_t)) if base.macro_plant_mae_t > 0 else None,
                status='limited_retrospective_improvement' if candidate.macro_plant_mae_t < base.macro_plant_mae_t else 'no_improvement')
        rows.append(row)
    return rows
