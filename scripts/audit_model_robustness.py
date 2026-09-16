"""Read-only model audit; synthetic stress tests are NOT empirical validation.

Run from the repository: python scripts/audit_model_robustness.py
Prints JSON without modifying processed data or trained artifacts. Exit code 1
means at least one robustness finding was reproduced, not a runner crash.
"""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clicomap.pipeline.common import DATA, PROCESSED, WEATHER_COLUMNS, boundaries
from clicomap.pipeline.model import ForecastBaseline
from clicomap.pipeline.spatial import weight_matrix
from clicomap.scenarios.assessment import simulate_paired
from clicomap.scenarios.regional import POLICY_SECTORS, POLLUTANTS, PolicyScenario

SEED = 20260910


def fixture():
    codes = ['11110', '11140', '11170']
    sectors = list(dict.fromkeys(s for group in POLICY_SECTORS.values() for s in group))
    emissions = pd.DataFrame([
        dict(sgg_code=code, year=2023, sector=sector,
             **{col: float(100 * (i + 1) * (j + 1)) for col in POLLUTANTS.values()})
        for i, code in enumerate(codes) for j, sector in enumerate(sectors)])
    edges = pd.DataFrame([
        dict(source_sgg=a, receptor_sgg=b, distance_km=20. * abs(i-j),
             bearing_deg=90. if j > i else 270., adjacent=abs(i-j) == 1)
        for i, a in enumerate(codes) for j, b in enumerate(codes) if a != b])
    return codes, emissions, edges


def policy(kind='ev_transition', reduction=20., target='11110'):
    return PolicyScenario(kind, (target,), '2024-01-01', '2024-12-31',
                          reduction, pollutants=('NOx',))


def paired(emissions, edges, codes, policies, **kwargs):
    return simulate_paired(emissions, edges, codes, policies, '2024-06-01', 2023, **kwargs)


def invariants():
    rng = np.random.default_rng(SEED)
    codes, template, edges = fixture()
    columns = ['delta_emission_tpy', 'neighbor_emission_exposure_tpy', 'delta_pm25']
    n = 50
    for _ in range(n):
        emissions = template.copy()
        emissions['nox_tpy'] = rng.uniform(0, 10000, len(emissions))
        saved = emissions.copy(deep=True)
        measures = [policy(reduction=float(rng.uniform(0, 100))),
                    policy('industrial_control', float(rng.uniform(0, 100)), codes[1])]
        reference = [policy(reduction=float(rng.uniform(0, 100)))]
        options = dict(sensitivity=(.001, .002, .004))
        result = paired(emissions, edges, codes, measures, reference_policies=reference, **options)
        same = paired(emissions, edges, codes, measures, reference_policies=measures, **options)
        reverse = paired(emissions, edges, codes, reference, reference_policies=measures, **options)
        np.testing.assert_allclose(same[columns], 0, atol=1e-10)
        np.testing.assert_allclose(result[columns], -reverse[columns], atol=1e-10)
        permuted = paired(emissions.iloc[::-1], edges.iloc[::-1], codes[::-1], measures,
                          reference_policies=reference, **options)
        np.testing.assert_allclose(result[columns],
                                   permuted.set_index('sgg_code').loc[codes, columns], atol=1e-10)
        scaled = emissions.copy()
        scaled['nox_tpy'] *= 3
        triple = paired(scaled, edges, codes, measures, reference_policies=reference, **options)
        np.testing.assert_allclose(triple[columns], result[columns] * 3, atol=1e-10)
        reordered = paired(emissions, edges, codes, measures[::-1], reference_policies=reference, **options)
        np.testing.assert_allclose(reordered[columns], result[columns], atol=1e-10)
        assert (result.scenario_emission_tpy >= -1e-10).all()
        assert (result.scenario_emission_tpy <= result.inventory_emission_tpy + 1e-10).all()
        assert (result.delta_pm25_low <= result.delta_pm25).all()
        assert (result.delta_pm25 <= result.delta_pm25_high).all()
        assert not result.policy_effect_validated.any()
        pd.testing.assert_frame_equal(emissions, saved)
        weather = pd.DataFrame({'sgg_code': codes, 'u10_ms': rng.normal(size=3), 'v10_ms': rng.normal(size=3)})
        w, _ = weight_matrix(edges, codes, weather)
        assert np.isfinite(w).all() and (w >= 0).all()
        np.testing.assert_allclose(w.sum(axis=1), 1)
        np.testing.assert_allclose(np.diag(w), 0)
    unknown_pm = paired(template, edges, codes, [policy()])
    assert unknown_pm.delta_pm25.isna().all()
    return {'random_cases': n, 'seed': SEED, 'status': 'pass',
            'properties': ['identical_packages_zero', 'swap_antisymmetry', 'region_row_permutation',
                           'inventory_scale_linearity', 'package_order', 'emission_bounds',
                           'assumed_range_order', 'no_false_validated_flag', 'no_input_mutation',
                           'wind_weights_finite_nonnegative_normalized_zero_diagonal', 'uncalibrated_pm_missing']}


def adversarial():
    codes, emissions, edges = fixture()
    findings, resolved = [], []

    def note(key, observed, evidence):
        (findings if observed else resolved).append({'id': key, **evidence})

    industrial = [policy('industrial_control')]
    full = paired(emissions, edges, codes, industrial)
    partial = emissions[~(emissions.sgg_code.eq(codes[0]) & emissions.sector.eq('생산공정'))]
    try:
        result = paired(partial, edges, codes, industrial)
        note('missing_entire_sector_not_detected', bool(result.reference_inventory_complete.iloc[0]),
             {'full_delta_tpy': float(full.delta_emission_tpy.iloc[0]),
              'partial_delta_tpy': float(result.delta_emission_tpy.iloc[0]),
              'partial_inventory_flag': bool(result.reference_inventory_complete.iloc[0])})
    except ValueError:
        note('missing_entire_sector_not_detected', False, {'rejected': True})

    integer = policy(reduction=20)
    floating = replace(integer, reduction_pct=20.0)
    try:
        result = paired(emissions, edges, codes, [integer, floating])
        note('numeric_equivalent_policy_duplicates', True,
             {'single_delta_tpy': float(paired(emissions, edges, codes, [integer]).delta_emission_tpy.iloc[0]),
              'duplicated_delta_tpy': float(result.delta_emission_tpy.iloc[0])})
    except ValueError:
        note('numeric_equivalent_policy_duplicates', False, {'rejected': True})

    w, quality = weight_matrix(edges, codes)
    wrong_order = quality.iloc[::-1].reset_index(drop=True)
    try:
        result = paired(emissions, edges, codes, [policy()], transport=(w, wrong_order))
        assigned = result.loc[result.delta_emission_tpy.ne(0), 'sgg_code'].tolist()
        note('precomputed_transport_order_unchecked', assigned != [codes[0]],
             {'intended_region': codes[0], 'assigned_regions': assigned})
    except ValueError:
        note('precomputed_transport_order_unchecked', False, {'rejected': True})

    invalid_edges = edges.copy()
    invalid_edges['adjacent'] = invalid_edges.adjacent.astype(float)
    invalid_edges.loc[invalid_edges.source_sgg.eq(codes[0]), 'adjacent'] = np.nan
    try:
        bad_w, bad_q = weight_matrix(invalid_edges, codes)
        note('invalid_adjacency_silent_flow_loss', bool(bad_w[0].sum() == 0 and not bad_q.isolated.iloc[0]),
             {'source_weight_sum': float(bad_w[0].sum()), 'isolated_flag': bool(bad_q.isolated.iloc[0])})
    except ValueError:
        note('invalid_adjacency_silent_flow_loss', False, {'rejected': True})

    # A positive synthetic training outcome with known slope. No real calibration.
    rng = np.random.default_rng(SEED)
    dates = pd.date_range('2020-01-01', periods=400)
    train = pd.DataFrame({'sgg_code': np.repeat(codes, len(dates)), 'date': np.tile(dates, len(codes))})
    for col in WEATHER_COLUMNS:
        train[col] = rng.normal(size=len(train))
    train['temperature_2m_c'] = rng.uniform(10, 20, len(train))
    train['dewpoint_temperature_2m_c'] -= 5
    train['surface_pressure_hpa'] += 1000
    train['pblh_m'] = 1000 + 100 * train.pblh_m
    train['precipitation_mm'] = np.abs(train.precipitation_mm)
    train['pm25'] = train.temperature_2m_c + 5
    model = ForecastBaseline().fit(train)
    normal_error = float(np.max(np.abs(model.predict(train) - train.pm25)))
    assert normal_error < 1e-8
    extreme = train.iloc[[0]].copy()
    extreme['temperature_2m_c'] = -20.
    extreme['dewpoint_temperature_2m_c'] = -25.
    try:
        predicted = float(model.predict(extreme).iloc[0])
        note('ols_negative_out_of_support_prediction', predicted < 0,
             {'training_max_abs_error': normal_error, 'test_temperature_c': -20, 'predicted_pm25': predicted})
    except ValueError:
        note('ols_negative_out_of_support_prediction', False, {'rejected': True})
    missing = train.iloc[[0]].copy()
    missing['u10_ms'] = np.nan
    try:
        predicted = float(model.predict(missing).iloc[0])
        note('ols_missing_prediction_not_rejected', not np.isfinite(predicted),
             {'returned_nonfinite': bool(not np.isfinite(predicted))})
    except ValueError:
        note('ols_missing_prediction_not_rejected', False, {'rejected': True})
    return {'findings': findings, 'not_reproduced_or_guarded': resolved}


def real_data():
    geo = boundaries()
    codes = geo.sgg_code.tolist()
    names = geo.set_index('sgg_code').sgg_name.to_dict()
    pm = pd.read_parquet(PROCESSED / 'pm25_sgg_daily.parquet')
    emissions = pd.read_parquet(PROCESSED / 'capss_sector_yearly.parquet')
    edges = pd.read_parquet(PROCESSED / 'spatial_edges.parquet')
    assert not pm.duplicated(['sgg_code', 'date']).any()
    assert not emissions.duplicated(['source_region', 'year', 'sector']).any()
    observed = pm.pm25.notna()
    assert observed.equals(pm.is_real)
    assert np.isfinite(pm.loc[observed, 'pm25']).all() and (pm.loc[observed, 'pm25'] >= 0).all()
    coverage = pm.assign(available=observed).groupby('sgg_code').available.mean()
    by_year = pm.assign(available=observed, year=pm.date.dt.year).groupby('year').available.agg(['sum', 'count', 'mean'])
    latest = int(emissions.year.max())
    mapped = emissions[emissions.sgg_code.isin(codes)]
    current = mapped[mapped.year.eq(latest)]
    inventory_checks = []
    for kind, sectors in POLICY_SECTORS.items():
        subset = current[current.sector.isin(sectors)]
        sector_counts = subset.groupby('sgg_code').sector.nunique().reindex(codes, fill_value=0)
        usable = subset.assign(known=subset.nox_tpy.notna()).groupby('sgg_code').known.all().reindex(codes, fill_value=False)
        inventory_checks.append({'policy': kind, 'expected_sector_count': len(sectors),
                                 'regions_with_fewer_sector_rows': int((sector_counts < len(sectors)).sum()),
                                 'present_rows_with_missing_NOx': int(subset.nox_tpy.isna().sum()),
                                 'regions_accepted_for_NOx_control': int(usable.sum()),
                                 'accepted_regions_with_fewer_sector_rows': int((usable & (sector_counts < len(sectors))).sum())})
    w, q = weight_matrix(edges, codes)
    totals = w.sum(axis=1)
    assert np.isfinite(w).all() and (w >= 0).all() and (np.diag(w) == 0).all()
    np.testing.assert_allclose(totals[~q.isolated], 1)
    np.testing.assert_allclose(totals[q.isolated], 0)
    source = codes.index('11110')
    top_default = set(np.argsort(w[source])[-5:])
    sweeps = []
    for max_km in (50., 100., 180., 300.):
        for decay_km in (30., 70., 150.):
            alt, _ = weight_matrix(edges, codes, max_km=max_km, decay_km=decay_km)
            row = alt[source]
            sweeps.append({'max_km': max_km, 'decay_km': decay_km,
                           'positive_receptors': int((row > 0).sum()),
                           'largest_receptor_weight': float(row.max()),
                           'top5_overlap_default': len(top_default & set(np.argsort(row)[-5:])),
                           'l1_from_default': float(np.abs(row - w[source]).sum())})
    absence = {name: (PROCESSED / name).exists() for name in
               ('weather_sgg_daily.parquet', 'policy_registry.parquet', 'model_panel.parquet')}
    absence['trained_baseline_model.json'] = (DATA / 'models' / 'baseline' / 'model.json').exists()
    return {'fixed_boundary_regions': len(codes), 'pm_rows': len(pm),
            'pm_date_min': str(pm.date.min().date()), 'pm_date_max': str(pm.date.max().date()),
            'pm_observed_rows': int(observed.sum()), 'pm_missing_rows': int((~observed).sum()),
            'pm_observed_fraction': float(observed.mean()),
            'pm_quality_counts': pm.quality_flag.value_counts().to_dict(),
            'pm_coverage_by_year': by_year.reset_index().to_dict('records'),
            'regions_below_80_percent_pm_coverage': int((coverage < .8).sum()),
            'pm_lowest_coverage': [{'sgg_code': code, 'name': names[code], 'fraction': float(value)}
                                   for code, value in coverage.nsmallest(10).items()],
            'capss_rows': len(emissions), 'capss_mapped_rows': len(mapped),
            'capss_years': sorted(map(int, emissions.year.unique())),
            'capss_latest_sector_checks': inventory_checks,
            'capss_missing_cells_by_pollutant': current[list(POLLUTANTS.values())].isna().sum().to_dict(),
            'materialized_inputs': absence, 'spatial_edges': len(edges),
            'no_weather_fallback_regions': int(q.weather_fallback.sum()),
            'distance_isolated_regions': q.loc[q.isolated, 'sgg_code'].tolist(),
            'distance_sweep': {'source': '11110', 'name': names['11110'],
                               'weather': 'none; distance-only assumption, not observed meteorology',
                               'cases': sweeps}}


def main():
    report = {'audit': '2026-09-10 model robustness review',
              'scope': 'read-only; synthetic tests plus local data checks; not real forecast validation',
              'invariants': invariants(), 'adversarial': adversarial(), 'real_data': real_data()}
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 1 if report['adversarial']['findings'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
