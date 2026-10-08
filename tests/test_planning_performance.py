"""Equivalence to the unprepared daily engine and bounded reuse contracts."""
from dataclasses import replace
import weakref

import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline.spatial import PreparedSpatial, weight_matrix
from clicomap.scenarios import assessment
from clicomap.scenarios.assessment import ReferencePathway, simulate_paired, simulate_period
from clicomap.scenarios.policy_schedule import is_operating
from clicomap.scenarios.project_assessment import (
    MASS_COLUMNS, RATE_COLUMNS, _aggregate, _simulate_projects, simulate_project, summarize_project,
)
from clicomap.scenarios.regional import PolicyScenario


@pytest.fixture
def case():
    codes = ['c', 'a', 'd', 'b', 'absent']
    rng = np.random.default_rng(701)
    emissions = pd.DataFrame([(code, sector, 2023, rng.uniform(10, 5000))
        for code in codes[:-1] for sector in ['도로이동오염원', '제조업 연소', 'other']],
        columns=['sgg_code', 'sector', 'year', 'nox_tpy'])
    emissions.loc[(emissions.sgg_code == 'd') & (emissions.sector == 'other'), 'nox_tpy'] = np.nan
    emissions = pd.concat([emissions, *[emissions.loc[emissions.sector.eq('제조업 연소')].assign(sector=s, nox_tpy=0.)
        for s in ('에너지산업 연소', '생산공정')]], ignore_index=True)
    # Irrelevant years/regions and repeated DataFrame indices must not affect selection.
    emissions = pd.concat([emissions, emissions.assign(year=2022),
                          emissions.iloc[:1].assign(sgg_code='outside')])
    edges = pd.DataFrame([(a, b, rng.uniform(1, 250), rng.uniform(-180, 180), bool(i % 2))
        for i, a in enumerate(codes[:-1]) for b in codes[:-1] if a != b],
        columns=['source_sgg', 'receptor_sgg', 'distance_km', 'bearing_deg', 'adjacent'])
    reference = [PolicyScenario('ev_transition', ('a',), '2024-02-27', '2024-12-31', 30., pollutants=('NOx',))]
    return emissions, edges, codes, reference


def weather_for(codes, dates):
    # Missing date, missing region, calm, missing and nonfinite components, changing directions.
    return pd.concat([pd.DataFrame({'sgg_code': codes[:-1], 'date': day,
        'u10_ms': [(-1.)**i * 2., 0., np.nan, np.inf], 'v10_ms': [1., 0., 2., 0.]})
        for i, day in enumerate(dates) if i != 2])


def original_daily(case, policies, dates, wind, pathway, annual_weights):
    emissions, edges, codes, reference = case
    rows = []
    for day in dates:
        today = None if wind is None else wind.loc[wind.date.eq(day)]
        if today is not None and today.empty:
            today = None
        # No prepared context: retains the original inventory filtering, policy
        # DataFrame operations and independent reference/scenario calculations.
        row = simulate_paired(emissions, edges, codes, policies, day, 2023,
                              reference_policies=reference, pathway=pathway, weather=today)
        active = {code for p in policies if p.fraction(day) > 0
                  and (p.pollutants is None or 'NOx' in p.pollutants) for code in p.targets}
        scheduled = {code for p in policies if is_operating(p, day) for code in p.targets}
        row['policy_active'] = row.sgg_code.isin(active)
        row['policy_scheduled'] = row.sgg_code.isin(scheduled)
        share = (1 / (366 if day.is_leap_year else 365)) if annual_weights is None else annual_weights.loc[day]
        for rate, mass in zip(RATE_COLUMNS[:3], MASS_COLUMNS):
            row[mass] = row[rate] * share
        row['reduction_tonnes'] = -row.delta_emission_tonnes
        row['temporal_allocation'] = ('uniform_annual_rate_no_activity_profile' if annual_weights is None
                                      else 'explicit_full_year_activity_weights')
        rows.append(row)
    return pd.concat(rows, ignore_index=True).sort_values(['date', 'sgg_code']).reset_index(drop=True)


@pytest.mark.parametrize('window', [('2024-02-27', '2024-03-03'), ('2024-12-28', '2025-01-05')])
@pytest.mark.parametrize('with_weather', [False, True])
@pytest.mark.parametrize('nonuniform', [False, True])
def test_multi_plan_daily_matches_unprepared_engine(case, window, with_weather, nonuniform):
    emissions, edges, codes, reference = case
    dates = pd.date_range(*window)
    wind = weather_for(codes, dates) if with_weather else None
    pathway = ReferencePathway(2.3, -1.7)
    ramp = replace(reference[0], reduction_pct=20., start_date=window[0], end_date=window[1], ramp_months=1)
    industry = PolicyScenario('industrial_control', ('d',), *window, 17., effect_mode='temporary')
    restriction = PolicyScenario('vehicle_restriction', ('a',), *window, 50., effect_mode='temporary',
        active_dates=tuple(dates[::2].strftime('%Y-%m-%d')), excluded_fraction=.1, compliance_fraction=.7,
        eligible_fraction=.6, time_activity_fraction=.4, daily_start_hour=6, daily_end_hour=18,
        target_group='test fleet')
    ignored = replace(reference[0], targets=('d',), pollutants=('SOx',))
    packages = [[ramp, industry, ignored], [restriction]]
    weights = None
    if nonuniform:
        full = pd.date_range(f'{dates[0].year}-01-01', f'{dates[-1].year}-12-31')
        weights = pd.Series(np.arange(len(full), dtype=float) % 13, index=full)
        weights /= weights.groupby(weights.index.year).transform('sum')
    before = [frame.copy(deep=True) for frame in [emissions, edges, *([] if wind is None else [wind])]]
    chunks = list(_simulate_projects(emissions, edges, codes, packages, *window, 2023,
        reference_policies=reference, pathway=pathway, weather=wind, annual_weights=weights))
    assert len(chunks) == len(dates.year.unique())
    for plan, policies in enumerate(packages):
        actual = pd.concat([chunk[plan] for chunk in chunks], ignore_index=True)
        expected = original_daily(case, policies, dates, wind, pathway, weights)
        pd.testing.assert_frame_equal(actual, expected, check_exact=True)
        assert actual.loc[actual.sgg_code.eq('absent'), 'isolated'].all()
        assert actual.loc[actual.sgg_code.isin(['d', 'absent']), 'reference_emission_tonnes'].isna().all()
        assert actual.loc[actual.sgg_code.eq('a'), 'delta_emission_tonnes'].gt(0).any()
    for actual, expected in zip([emissions, edges, *([] if wind is None else [wind])], before):
        pd.testing.assert_frame_equal(actual, expected)


def test_period_preparation_matches_original_daily_with_sensitivity(case):
    emissions, edges, codes, reference = case
    dates = pd.date_range('2024-02-28', '2024-03-02')
    wind = weather_for(codes, dates)
    policies = [replace(reference[0], reduction_pct=15., ramp_months=2)]
    kwargs = dict(reference_policies=reference, weather=wind, sensitivity=(.001, .002, .003),
                  pathway=ReferencePathway(3., -2.))
    actual, monthly = simulate_period(emissions, edges, codes, policies, dates[0], dates[-1], 2023, **kwargs)
    expected = []
    for day in dates:
        today = wind.loc[wind.date.eq(day)]
        expected.append(simulate_paired(emissions, edges, codes, policies, day, 2023,
            **(kwargs | {'weather': None if today.empty else today})))
    expected = pd.concat(expected, ignore_index=True)
    pd.testing.assert_frame_equal(actual[expected.columns], expected, check_exact=True)
    assert monthly.evaluated_days.sum() == len(dates) * len(codes)


def test_transport_and_reference_shared_without_retaining_daily_matrices(case, monkeypatch):
    emissions, edges, codes, reference = case
    dates = pd.date_range('2024-02-27', periods=6)
    wind = weather_for(codes, dates)
    counts = {'prepare': 0, 'weights': 0, 'regional': 0}
    matrices = []
    for cls, name, key in [(PreparedSpatial, '__init__', 'prepare'), (PreparedSpatial, 'weights', 'weights'),
                           (assessment, 'simulate_regional', 'regional')]:
        original = getattr(cls, name)
        def counted(*args, _original=original, _key=key, **kwargs):
            counts[_key] += 1
            result = _original(*args, **kwargs)
            if _key == 'weights':
                matrices.append(weakref.ref(result[0]))
                # Distance, previous wind, and the matrix just constructed.
                assert sum(matrix() is not None for matrix in matrices) <= 3
            return result
        monkeypatch.setattr(cls, name, counted)
    packages = [[replace(reference[0], reduction_pct=20.)], [replace(reference[0], reduction_pct=40.)]]
    chunks = list(_simulate_projects(emissions, edges, codes, packages, dates[0], dates[-1], 2023,
                                    reference_policies=reference, weather=wind))
    assert len(chunks) == 1
    assert counts == {'prepare': 1, 'weights': 6, 'regional': 18}
    assert all(matrix() is None for matrix in matrices)


def test_prepared_spatial_matches_independent_source_loop(case):
    _, edges, codes, _ = case
    prepared = PreparedSpatial(edges, codes)
    before = edges.copy(deep=True)
    for u, v in [(2., -1.), (-2., 1.), (0., 0.), (.1, .1), (np.nan, 2.), (np.inf, 0.)]:
        wind = pd.DataFrame({'sgg_code': codes, 'u10_ms': u, 'v10_ms': v})
        actual, quality = prepared.weights(wind)
        expected = np.zeros_like(actual)
        for i, code in enumerate(codes):
            part = edges.loc[edges.source_sgg.eq(code)]
            base = np.exp(-part.distance_km.to_numpy() / 70) * (1 + part.adjacent.to_numpy().astype(float))
            base[part.distance_km.to_numpy() > 180] = 0
            speed = np.hypot(u, v)
            fallback = not np.isfinite([u, v]).all() or speed < .5 or speed == 0
            weights = base.copy()
            if not fallback:
                angles = np.deg2rad(part.bearing_deg.to_numpy())
                weights *= np.maximum((u * np.sin(angles) + v * np.cos(angles)) / speed, 0)**2
                if weights.sum() == 0:
                    fallback, weights = True, base
            if weights.sum():
                expected[i, [codes.index(c) for c in part.receptor_sgg]] = weights / weights.sum()
            assert quality.weather_fallback.iloc[i] == (fallback or weights.sum() == 0)
            assert quality.isolated.iloc[i] == (weights.sum() == 0)
        np.testing.assert_allclose(actual, expected, rtol=1e-15, atol=1e-16)
        ordinary, ordinary_quality = weight_matrix(edges, codes, wind)
        np.testing.assert_array_equal(actual, ordinary)
        pd.testing.assert_frame_equal(quality, ordinary_quality)
    pd.testing.assert_frame_equal(edges, before)


@pytest.mark.parametrize('invalid', ['duplicate', 'self', 'negative', 'nan', 'codes', 'distance', 'calm'])
def test_prepared_spatial_rejects_invalid_inputs(case, invalid):
    _, edges, codes, _ = case
    kwargs = {}
    if invalid == 'duplicate':
        edges = pd.concat([edges, edges.iloc[:1]])
    elif invalid == 'self':
        edges.loc[0, 'receptor_sgg'] = edges.loc[0, 'source_sgg']
    elif invalid in ('negative', 'nan'):
        edges.loc[0, 'distance_km'] = -1 if invalid == 'negative' else np.nan
    elif invalid == 'codes':
        codes = codes + codes[:1]
    else:
        kwargs['max_km' if invalid == 'distance' else 'calm_ms'] = 0 if invalid == 'distance' else -1
    for prepare in (PreparedSpatial, weight_matrix):
        with pytest.raises(ValueError):
            prepare(edges, codes, **kwargs)


@pytest.mark.parametrize('invalid', ['duplicate', 'negative', 'infinite', 'target_missing', 'package', 'weather', 'calendar'])
def test_optimized_project_preserves_input_rejections(case, invalid):
    emissions, edges, codes, reference = case
    policies = reference
    wind = None
    if invalid == 'duplicate':
        emissions = pd.concat([emissions, emissions.iloc[:1]])
    elif invalid in ('negative', 'infinite'):
        emissions.iloc[0, emissions.columns.get_loc('nox_tpy')] = -1 if invalid == 'negative' else np.inf
    elif invalid == 'target_missing':
        policies = [replace(reference[0], targets=('absent',))]
    elif invalid == 'package':
        policies = [reference[0], replace(reference[0], assumption_note='same policy')]
    else:
        wind = weather_for(codes, pd.date_range('2024-02-27', periods=2))
        if invalid == 'weather':
            # Reject duplicate weather even outside the evaluation window.
            wind = pd.concat([wind, wind.iloc[:1]]).assign(date=pd.Timestamp('2020-01-01'))
        else:
            wind['date'] += pd.Timedelta(hours=1)
    with pytest.raises(ValueError):
        list(simulate_project(emissions, edges, codes, policies, '2024-02-27', '2024-03-01', 2023, weather=wind))


def test_strict_aggregation_preserves_original_rounding_missing_and_ragged_groups():
    rng = np.random.default_rng(44)
    daily = pd.DataFrame({'sgg_code': np.repeat(['a', 'b', 'c'], [366, 366, 17])})
    for name in [*MASS_COLUMNS, *RATE_COLUMNS]:
        daily[name] = rng.normal(0, 10000, len(daily))
        daily.loc[367, name] = np.nan
    daily['date'] = pd.Timestamp('2024-01-01')
    daily['policy_active'] = True
    daily['policy_scheduled'] = True
    daily['weather_fallback'] = False
    daily['targeted'] = True
    strict_sum = lambda x: x.sum() if x.notna().all() else np.nan
    strict_mean = lambda x: x.mean() if x.notna().all() else np.nan
    expected = daily.groupby('sgg_code').agg(**{n: (n, strict_sum) for n in MASS_COLUMNS},
        **{n: (n, strict_mean) for n in RATE_COLUMNS}, evaluated_days=('date', 'size'),
        active_days=('policy_active', 'sum'), scheduled_days=('policy_scheduled', 'sum'),
        weather_fallback_fraction=('weather_fallback', 'mean'), targeted=('targeted', 'max')).reset_index()
    expected['reduction_tonnes'] = -expected.delta_emission_tonnes
    pd.testing.assert_frame_equal(_aggregate(daily, ['sgg_code']), expected, check_exact=True)
    chunks = [daily, daily.assign(date=pd.Timestamp('2025-01-01'))]
    totals, yearly = summarize_project(chunks, resolution='annual', region='a')
    original = yearly.groupby('sgg_code').agg(**{n: (n, strict_sum) for n in MASS_COLUMNS},
        evaluated_days=('evaluated_days', 'sum'), active_days=('active_days', 'sum'),
        scheduled_days=('scheduled_days', 'sum'), targeted=('targeted', 'max'))
    for name in [*RATE_COLUMNS, 'weather_fallback_fraction']:
        original[name] = (yearly[name] * yearly.evaluated_days).groupby(yearly.sgg_code).agg(strict_sum) / original.evaluated_days
    original['reduction_tonnes'] = -original.delta_emission_tonnes
    pd.testing.assert_frame_equal(totals, original.reset_index(), check_exact=True)
