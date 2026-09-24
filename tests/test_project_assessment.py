"""Independent schedule, mass and aggregation checks for long/short plans."""
from dataclasses import replace
import numpy as np
import pandas as pd
import pytest

from clicomap.scenarios.regional import PolicyScenario
from clicomap.scenarios.assessment import ReferencePathway, simulate_paired
from clicomap.scenarios.project_assessment import simulate_project, summarize_project


@pytest.fixture
def inventory():
    codes = ['11110', '11140']
    emissions = pd.DataFrame({'sgg_code': codes, 'sector': ['도로이동오염원'] * 2,
                             'year': [2023] * 2, 'nox_tpy': [3650., np.nan]})
    edges = pd.DataFrame({'source_sgg': codes, 'receptor_sgg': codes[::-1],
                         'distance_km': [10., 10.], 'bearing_deg': [90., 270.], 'adjacent': [False, False]})
    return emissions, edges, codes


def restriction(**kwargs):
    values = dict(policy_type='vehicle_restriction', targets=('11110',), start_date='2025-01-01',
        end_date='2025-01-07', reduction_pct=50., eligible_fraction=.2, effect_mode='temporary',
        excluded_fraction=.1, compliance_fraction=.8, activity_reduction_fraction=1.,
        target_group='synthetic fleet', active_dates=('2025-01-01', '2025-01-03', '2025-01-06'))
    return PolicyScenario(**(values | kwargs))


def test_three_day_restriction_and_zero_compliance(inventory):
    policy = restriction()
    policy.validate(inventory[2])
    daily = pd.concat(simulate_project(*inventory, [policy], '2025-01-01', '2025-01-07', 2023))
    local = daily.loc[daily.sgg_code.eq('11110')]
    np.testing.assert_allclose(local.reduction_tonnes, [.72, 0, .72, 0, 0, .72, 0], atol=1e-12)
    assert local.reduction_tonnes.sum() == pytest.approx(2.16)
    assert policy.fraction('2025-01-08') == 0
    assert replace(policy, compliance_fraction=0).fraction('2025-01-01') == 0
    assert replace(policy, time_activity_fraction=.4).fraction('2025-01-01') == pytest.approx(.0288)


def test_ev_persistence_multiple_years_and_missing_baseline(inventory):
    policy = PolicyScenario('ev_transition', ('11110',), '2024-02-01', '2024-12-31', 20., ramp_months=2)
    chunks = list(simulate_project(*inventory, [policy], '2024-01-01', '2026-12-31', 2023))
    assert [len(chunk) for chunk in chunks] == [732, 730, 730]
    totals, annual = summarize_project(iter(chunks), resolution='annual', region='11110')
    for year in ('2025', '2026'):
        row = annual.loc[annual.sgg_code.eq('11110') & annual.period.eq(year)].iloc[0]
        assert row.reduction_tonnes == pytest.approx(730.)
    local = totals.set_index('sgg_code').loc['11110']
    assert local.reduction_tonnes == pytest.approx(annual.loc[annual.sgg_code.eq('11110')].reduction_tonnes.sum())
    assert local.evaluated_days == 1096
    assert pd.isna(totals.set_index('sgg_code').loc['11140'].reference_emission_tonnes)
    assert totals.set_index('sgg_code').loc['11140'].delta_emission_tonnes == 0


@pytest.mark.parametrize('weather', [False, True])
def test_grouped_mass_matches_original_daily_engine(inventory, weather):
    policies = [PolicyScenario('ev_transition', ('11110',), '2024-02-28', '2024-03-04', 20., ramp_months=1)]
    wind = pd.DataFrame({'sgg_code': inventory[2], 'date': [pd.Timestamp('2024-03-01')] * 2,
                         'u10_ms': [2., 2.], 'v10_ms': [0., 0.]}) if weather else None
    daily = pd.concat(simulate_project(*inventory, policies, '2024-02-26', '2024-03-04', 2023, weather=wind))
    expected = pd.concat([simulate_paired(*inventory, policies, day, 2023,
        weather=None if wind is None or not wind.date.eq(day).any() else wind.loc[wind.date.eq(day)])
        for day in pd.date_range('2024-02-26', '2024-03-04')], ignore_index=True)
    keys = ['date', 'sgg_code']
    columns = ['reference_emission_tpy', 'delta_emission_tpy', 'neighbor_emission_exposure_tpy']
    np.testing.assert_allclose(daily.set_index(keys)[columns], expected.set_index(keys).sort_index()[columns], equal_nan=True)
    np.testing.assert_allclose(daily.delta_emission_tonnes, daily.delta_emission_tpy / 366)


def test_activity_profile_is_annual_not_event_normalized(inventory):
    dates = pd.date_range('2025-01-01', '2025-12-31')
    weights = pd.Series(0., index=dates)
    weights.iloc[:3] = [.1, .2, .7]
    policy = restriction(active_dates=None, excluded_fraction=0, eligible_fraction=1, compliance_fraction=1)
    daily = pd.concat(simulate_project(*inventory, [policy], '2025-01-01', '2025-01-02', 2023, annual_weights=weights))
    assert daily.loc[daily.sgg_code.eq('11110')].reduction_tonnes.sum() == pytest.approx(3650 * .3 * .5)
    with pytest.raises(ValueError, match='complete years'):
        list(simulate_project(*inventory, [policy], '2025-01-01', '2025-01-02', 2023, annual_weights=weights.iloc[:2]))


@pytest.mark.parametrize('change', [
    {'active_dates': ()}, {'active_dates': ('2025-01-08',)}, {'active_dates': ('2025-01-01',) * 2},
    {'daily_start_hour': 21, 'daily_end_hour': 6}, {'compliance_fraction': float('nan')},
    {'effect_mode': 'persistent'}, {'ramp_months': 2}, {'target_group': ''},
])
def test_invalid_restriction_contract(change):
    with pytest.raises(ValueError):
        restriction(**change).validate(['11110'])


def test_identical_plans_zero_and_projection_limits(inventory):
    policy = restriction()
    daily = pd.concat(simulate_project(*inventory, [policy], '2025-01-01', '2025-01-07', 2023,
                                      reference_policies=[policy], pathway=ReferencePathway(2., -1.)))
    assert daily.delta_emission_tonnes.eq(0).all()
    with pytest.raises(ValueError, match='five years'):
        list(simulate_project(*inventory, [policy], '2028-01-01', '2029-01-01', 2023))
