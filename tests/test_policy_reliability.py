"""Leakage, missingness and attribution accounting contracts on synthetic data."""
import numpy as np
import pandas as pd
import pytest
from clicomap.research_validation.policy_reliability import (
    WEATHER, checked_panel, background_forecast, weather_attribution, event_changes, interval_radius)


def sample():
    dates = pd.date_range('2018-01-01', '2025-12-31')
    rng = np.random.default_rng(11)
    n = len(dates)
    frame = pd.DataFrame(dict(sgg_code='11110', date=dates,
        wind_speed_mean_ms=rng.uniform(.5, 7, n), pblh_m=rng.uniform(50, 2000, n),
        precipitation_mm=rng.uniform(0, 20, n), temperature_2m_c=rng.normal(15, 10, n)))
    frame['pm25'] = 35 - 2*frame.wind_speed_mean_ms - 2*np.log1p(frame.pblh_m) + rng.normal(0, 1, n)
    return frame


def test_quality_rejects_join_blowup_and_preserves_unqualified_targets():
    panel = sample().iloc[:5]
    observed = panel[['sgg_code','date','pm25']].assign(quality_flag='observed',is_real=True,is_interpolated=False)
    observed.loc[0, 'is_interpolated'] = True
    weather = panel.drop(columns='pm25').assign(quality_flag='reanalysis',valid_hours=24,is_interpolated=False)
    weather.loc[1,'valid_hours'] = 23
    out, quality = checked_panel(observed, weather)
    assert pd.isna(out.pm25.iloc[0]) and out.pm25.iloc[1] == panel.pm25.iloc[1]
    assert out.loc[1,list(WEATHER)].isna().all()
    assert not pd.isna(observed.pm25.iloc[0])
    assert quality['valid_pm_days'] == 4 and quality['weather_qualified_rows'] == 4
    with pytest.raises(ValueError,match='duplicate'):
        checked_panel(pd.concat([observed,observed.iloc[:1]]),weather)


def test_future_target_and_today_weather_do_not_leak_into_selection_or_today_forecast():
    frame = sample()
    model, _, prediction = background_forecast(frame)
    changed = frame.copy()
    changed.loc[changed.date.dt.year.eq(2025), 'pm25'] += 100
    later, _, changed_prediction = background_forecast(changed)
    assert model['selection'] == later['selection'] and model['trials'] == later['trials']
    assert prediction.selected_pretest.iloc[0] == changed_prediction.selected_pretest.iloc[0]
    assert (prediction.selected_pretest_upper-prediction.selected_pretest).to_numpy() == pytest.approx(
        (changed_prediction.selected_pretest_upper-changed_prediction.selected_pretest).to_numpy())
    day=pd.Timestamp('2025-03-03')
    changed=frame.copy();changed.loc[changed.date.eq(day),list(WEATHER)]=500
    _,_,other=background_forecast(changed)
    assert prediction.loc[prediction.date.eq(day),'selected_pretest'].iloc[0] == other.loc[other.date.eq(day),'selected_pretest'].iloc[0]


def test_signed_weather_contributions_reconcile_and_events_never_become_causal_effects():
    frame = sample()
    _, factors, daily = weather_attribution(frame,2025)
    contribution_fields=[field+'_contribution' for field in WEATHER]
    np.testing.assert_allclose(daily.weather_sum, daily[contribution_fields].sum(axis=1))
    np.testing.assert_allclose(daily.observed, daily.same_calendar_mean_weather+daily.weather_sum+daily.unexplained_residual)
    assert factors.set_index('factor').loc['wind_speed_mean_ms','permutation_mae_increase'] > 0
    events=[dict(id='a',date='2025-01-21',sido_prefixes=['11']),dict(id='b',date='2025-01-22',sido_prefixes=['11'])]
    rows=event_changes(daily,events,'11110')
    assert all(row['overlaps_other_listed_event'] and row['policy_effect_ug_m3'] is None for row in rows)
    for row in rows:
        assert row['observed_after_minus_before'] == pytest.approx(sum(row[field+'_after_minus_before']
            for field in ('weather_sum','same_calendar_mean_weather','unexplained_residual')))
    daily.loc[daily.date.eq('2025-01-20'),'observed']=np.nan
    assert event_changes(daily,events,'11110')[0]['observed_after_minus_before'] is None
    assert event_changes(daily,events,'26110')[0]['listed_in_scope'] is False  # not proof of untreated status


def test_interval_uses_finite_sample_rank_and_rejects_tiny_calibration():
    assert interval_radius(np.arange(100),.9) == 90
    with pytest.raises(ValueError):interval_radius(np.arange(59))
