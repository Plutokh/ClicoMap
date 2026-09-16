"""Synthetic arithmetic/contract tests, not observed policy-effect validation."""
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from clicomap.scenarios.assessment import ReferencePathway, simulate_paired, simulate_period
from clicomap.scenarios.regional import PolicyScenario


@pytest.fixture
def inputs():
    codes = ['11110', '11140', '11170']
    inventory = pd.DataFrame({'sgg_code': codes, 'sector': ['도로이동오염원'] * 3,
                              'year': [2023] * 3, 'nox_tpy': [100., 200., 300.],
                              'sox_tpy': [10., 20., 30.]})
    edges = pd.DataFrame({'source_sgg': ['11110', '11110', '11140', '11140', '11170', '11170'],
                         'receptor_sgg': ['11140', '11170', '11110', '11170', '11110', '11140'],
                         'distance_km': [10.] * 6, 'bearing_deg': [90, -90, -90, -90, 90, 90],
                         'adjacent': [False] * 6})
    policy = PolicyScenario('ev_transition', ('11110',), '2024-01-01', '2024-12-31', 20,
                            pollutants=('NOx',))
    return inventory, edges, codes, policy


def run(inputs, policies=None, **kwargs):
    inventory, edges, codes, policy = inputs
    return simulate_paired(inventory, edges, codes, [policy] if policies is None else policies,
                            '2024-06-01', 2023, **kwargs)


def test_identical_packages_have_zero_delta_under_shared_conditions(inputs):
    policy = inputs[3]
    weather = pd.DataFrame({'sgg_code': inputs[2], 'u10_ms': [2.] * 3, 'v10_ms': [0.] * 3})
    out = run(inputs, reference_policies=[policy], pathway=ReferencePathway(10, -2),
              weather=weather, sensitivity=(.01, .02, .03))
    assert np.allclose(out.delta_emission_tpy, 0)
    assert np.allclose(out.delta_pm25, 0)
    assert np.allclose(out.reference_emission_tpy, out.scenario_emission_tpy)
    assert out.background_mode.eq('shared_external_boundary_not_quantified').all()
    assert not out.policy_effect_validated.any()


def test_stronger_and_weaker_complete_packages_not_double_applied(inputs):
    policy = inputs[3]
    stronger = run(inputs, policies=[replace(policy, reduction_pct=40)], reference_policies=[policy])
    assert stronger.reference_emission_tpy.iloc[0] == pytest.approx(80)
    assert stronger.scenario_emission_tpy.iloc[0] == pytest.approx(60)
    assert stronger.delta_emission_tpy.iloc[0] == pytest.approx(-20)  # not 80*(1-.4)-80
    weaker = run(inputs, policies=[], reference_policies=[policy], sensitivity=(.01, .02, .03))
    assert weaker.delta_emission_tpy.iloc[0] == pytest.approx(20)
    assert (weaker.delta_pm25_low <= weaker.delta_pm25).all()
    assert (weaker.delta_pm25 <= weaker.delta_pm25_high).all()


def test_shared_pathway_and_pollutant_scope(inputs):
    out = run(inputs, pathway=ReferencePathway(10, -10))
    assert out.pathway_multiplier.iloc[0] == pytest.approx(.99)
    assert out.delta_emission_tpy.iloc[0] == pytest.approx(-19.8)
    other = run(inputs, pollutant='SOx')
    assert other.delta_emission_tpy.eq(0).all()
    assert other.delta_pm25.isna().all()
    with pytest.raises(ValueError, match='pathway'):
        run(inputs, pathway=ReferencePathway(-100, 0))


def test_implementation_lag_stock_and_operational_controls(inputs):
    policy = replace(inputs[3], start_date='2024-01-31', implementation_lag_months=1, ramp_months=1)
    policy.validate(inputs[2])
    assert policy.effective_start() == pd.Timestamp('2024-02-29')
    assert policy.fraction('2024-02-28') == 0
    assert 0 < policy.fraction('2024-02-29') < .2
    assert policy.fraction('2024-03-28') == pytest.approx(.2)
    assert policy.fraction('2025-02-01') == pytest.approx(.2)
    permanent = replace(policy, policy_type='industrial_control')
    temporary = replace(permanent, effect_mode='temporary')
    assert permanent.fraction('2025-02-01') == pytest.approx(.2)
    assert temporary.fraction('2025-02-01') == 0
    with pytest.raises(ValueError, match='stock'):
        replace(policy, effect_mode='temporary').validate(inputs[2])
    with pytest.raises(ValueError, match='commissioning'):
        replace(policy, implementation_lag_months=24).validate(inputs[2])


def test_double_counting_and_extrapolation_guards(inputs):
    policy = inputs[3]
    with pytest.raises(ValueError, match='Duplicate identical'):
        run(inputs, policies=[policy, policy])
    with pytest.raises(ValueError, match='double-counting'):
        run(inputs, policies=[replace(policy, start_date='2023-01-01')])
    with pytest.raises(ValueError, match='five years'):
        simulate_paired(*inputs[:3], [policy], '2029-01-01', 2023)
    with pytest.raises(ValueError, match='boundary'):
        run(inputs, background_case='')


def test_daily_wind_changes_and_true_partial_month_mean(inputs):
    inventory, edges, codes, policy = inputs
    dates = pd.to_datetime(['2024-02-28', '2024-02-29'])
    weather = pd.DataFrame({'sgg_code': ['11110'] * 2, 'date': dates, 'u10_ms': [2., -2.], 'v10_ms': [0., 0.]})
    daily, monthly = simulate_period(inventory, edges, codes, [policy], dates[0], dates[-1], 2023,
                                     weather=weather)
    east = daily[daily.sgg_code.eq('11140')]
    west = daily[daily.sgg_code.eq('11170')]
    assert east.neighbor_emission_exposure_tpy.tolist() == pytest.approx([-20, 0])
    assert west.neighbor_emission_exposure_tpy.tolist() == pytest.approx([0, -20])
    assert monthly.evaluated_days.eq(2).all()
    assert monthly.loc[monthly.sgg_code.eq('11140'), 'neighbor_emission_exposure_tpy'].iloc[0] == pytest.approx(-10)
    assert monthly.loc[monthly.sgg_code.eq('11110'), 'period_emission_delta_tonnes'].iloc[0] == pytest.approx(-40 / 366)
    assert monthly.valid_pm25_days.eq(0).all()
    assert monthly.delta_pm25.isna().all()
    assert monthly.calendar_timezone.eq('Asia/Seoul').all()
    assert monthly.pollutant.eq('NOx').all()
    assert monthly.evaluation_start.eq(dates[0]).all()


def test_missing_weather_day_is_explicit_and_not_forward_filled(inputs):
    inventory, edges, codes, policy = inputs
    weather = pd.DataFrame({'sgg_code': codes, 'date': pd.to_datetime(['2024-01-01'] * 3),
                            'u10_ms': [2., -2., 2.], 'v10_ms': [0.] * 3})
    daily, monthly = simulate_period(inventory, edges, codes, [policy], '2024-01-01', '2024-01-02', 2023,
                                     weather=weather, sensitivity=(.01, .02, .03))
    assert daily[daily.date.eq('2024-01-02')].weather_fallback.all()
    assert monthly.weather_fallback_days.eq(1).all()
    assert monthly.valid_pm25_days.eq(2).all()
    with pytest.raises(ValueError, match='Duplicate'):
        simulate_period(inventory, edges, codes, [policy], '2024-01-01', '2024-01-02', 2023,
                         weather=pd.concat([weather, weather.iloc[:1]]))
    with pytest.raises(ValueError, match='366'):
        simulate_period(inventory, edges, codes, [policy], '2024-01-01', '2025-01-01', 2023)


def test_missing_unaffected_sector_does_not_become_complete_inventory(inputs):
    inventory, edges, codes, policy = inputs
    unknown = inventory.iloc[:1].assign(sector='생산공정', nox_tpy=np.nan)
    out = run((pd.concat([inventory, unknown]), edges, codes, policy))
    assert out.delta_emission_tpy.iloc[0] == pytest.approx(-20)
    assert np.isnan(out.reference_emission_tpy.iloc[0])
    assert not out.reference_inventory_complete.iloc[0]


def test_vectorized_weights_preserve_code_order_and_isolation(inputs):
    from clicomap.pipeline.spatial import weight_matrix
    codes = list(reversed(inputs[2]))
    wind = pd.DataFrame({'sgg_code': codes, 'u10_ms': [0.] * 3, 'v10_ms': [0.] * 3})
    weights, quality = weight_matrix(inputs[1], codes, wind, calm_ms=0)
    assert np.allclose(weights.sum(axis=1), 1)
    assert np.diag(weights).sum() == 0
    assert quality.sgg_code.tolist() == codes
    assert quality.weather_fallback.all()
    weights, quality = weight_matrix(inputs[1], codes, wind, max_km=1)
    assert weights.sum() == 0 and quality.isolated.all()


def test_policy_calendar_days_and_order_independent_duplicate_guard(inputs):
    policy = inputs[3]
    for start in ['2024-01-01T12:00:00', '2024-01-01T00:00:00+09:00', 'NaT']:
        with pytest.raises(ValueError, match='calendar days'):
            replace(policy, start_date=start).validate(inputs[2])
    first = replace(policy, targets=tuple(inputs[2]), pollutants=('NOx', 'SOx'))
    reordered = replace(first, targets=tuple(reversed(inputs[2])), pollutants=('SOx', 'NOx'))
    with pytest.raises(ValueError, match='Duplicate identical'):
        run(inputs, policies=[first, reordered])


def test_vectorized_weights_match_independent_source_loop(inputs):
    from clicomap.pipeline.spatial import weight_matrix
    rng = np.random.default_rng(17)
    codes = ['11110', '11140', '11170', '99999']
    edges = inputs[1].copy()
    edges['distance_km'] = rng.uniform(5, 250, len(edges))
    edges['bearing_deg'] = rng.uniform(-180, 180, len(edges))
    edges['adjacent'] = [True, False] * 3
    wind = pd.DataFrame({'sgg_code': codes, 'u10_ms': [2., np.nan, 0., -3.],
                         'v10_ms': [-1., np.nan, 0., 2.]})
    actual, quality = weight_matrix(edges, codes, wind)
    expected = np.zeros_like(actual)
    for i, source in enumerate(codes):
        part = edges[edges.source_sgg.eq(source)]
        base = np.exp(-part.distance_km.to_numpy() / 70) * (1 + part.adjacent.to_numpy().astype(float))
        base[part.distance_km.to_numpy() > 180] = 0
        u, v = wind.loc[wind.sgg_code.eq(source), ['u10_ms', 'v10_ms']].iloc[0]
        speed = np.hypot(u, v)
        fallback = not np.isfinite([u, v]).all() or speed < .5
        weights = base.copy()
        if not fallback:
            angle = np.deg2rad(part.bearing_deg.to_numpy())
            weights *= np.maximum((u * np.sin(angle) + v * np.cos(angle)) / speed, 0)**2
            if weights.sum() == 0:
                fallback = True
                weights = base
        total = weights.sum()
        if total:
            expected[i, [codes.index(code) for code in part.receptor_sgg]] = weights / total
        assert quality.isolated.iloc[i] == (total == 0)
        assert quality.weather_fallback.iloc[i] == (fallback or total == 0)
    assert np.allclose(actual, expected)
