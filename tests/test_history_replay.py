"""Observed X/Y pairing retains gaps, scopes geography and does not invent causes."""
import numpy as np
import pandas as pd
import pytest
from clicomap.data_access.history_replay import prepare_history


def test_pairing_gaps_units_high_days_and_no_input_mutation():
    dates = pd.date_range('2025-01-01', '2025-01-31')
    daily = pd.DataFrame(dict(date=dates, sgg_code='11110', pm25=[10.]*30 + [100.]))
    daily = daily.drop(index=1)  # A missing row remains a missing calendar day.
    weather = pd.DataFrame(dict(date=dates[::-1], sgg_code='11110', wind_speed_mean_ms=range(31),
        temperature_2m_c=-5., precipitation_mm=0.))
    weather.loc[0, 'wind_speed_mean_ms'] = -1.
    before_d, before_w = daily.copy(deep=True), weather.copy(deep=True)
    result = prepare_history(daily, weather, '11110')
    full = result['daily']
    assert len(full) == 31 and pd.isna(full.iloc[1].pm25)
    assert full.iloc[0].wind_speed_mean_ms == 30.  # Date-aligned, never row-aligned.
    assert pd.isna(full.iloc[-1].wind_speed_mean_ms)
    assert full.temperature_2m_c.eq(-5.).all()
    assert full.iloc[-1].high_day and not full.iloc[0].high_day
    assert pd.isna(full.iloc[1].high_day)
    assert result['monthly'].iloc[0].valid_days == 30
    assert result['monthly'].iloc[0].expected_days == 31
    assert result['weekday'].valid_days.sum() == 30
    pd.testing.assert_frame_equal(daily, before_d)
    pd.testing.assert_frame_equal(weather, before_w)


def test_few_observations_and_nonfinite_values_are_not_zero_or_outliers():
    daily = pd.DataFrame(dict(date=pd.date_range('2025-03-01', periods=5), sgg_code='11110',
        pm25=[np.inf, -1., np.nan, 0., 100.]))
    result = prepare_history(daily, pd.DataFrame(), '11110')
    assert result['daily'].pm25.notna().sum() == 2
    assert result['daily'].high_day.isna().all()
    assert result['monthly'].iloc[0].pm25 == 50.
    assert prepare_history(daily, pd.DataFrame(), '11140')['daily'].empty


@pytest.mark.parametrize('source', ['observed', 'weather'])
def test_duplicate_selected_region_date_rejected(source):
    daily = pd.DataFrame(dict(date=['2025-01-01'], sgg_code=['11110'], pm25=[1.]))
    weather = daily.drop(columns='pm25').assign(pblh_m=50.)
    if source == 'observed': daily = pd.concat([daily, daily])
    else: weather = pd.concat([weather, weather])
    with pytest.raises(ValueError, match='중복'):
        prepare_history(daily, weather, '11110')


def test_foreign_region_and_missing_weather_do_not_leak_or_fill():
    daily = pd.DataFrame(dict(date=['2025-01-01', '2025-01-02'], sgg_code=['11110', '11110'], pm25=[1., 2.]))
    weather = pd.DataFrame(dict(date=['2025-01-01', '2025-01-01'], sgg_code=['11110', '11140'], pblh_m=[50., 99999.]))
    full = prepare_history(daily, weather, '11110')['daily']
    assert full.iloc[0].pblh_m == 50. and pd.isna(full.iloc[1].pblh_m)
