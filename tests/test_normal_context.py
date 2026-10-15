import numpy as np
import pandas as pd
import pytest
from clicomap.research_validation.normal_context import features, evaluate


def synthetic():
    dates=pd.date_range('2021-01-01','2024-12-31')
    pm=20.+5.*np.sin(np.arange(len(dates))/50)+np.sin(np.arange(len(dates)))
    daily=pd.DataFrame(dict(date=dates,pm25=pm))
    weather=pd.DataFrame(dict(date=dates,wind_speed_mean_ms=3.+np.cos(np.arange(len(dates))/20)))
    return daily,weather


def test_features_use_past_calendar_days_and_no_future_weather_or_target():
    daily,weather=synthetic()
    _,original=features(daily,weather)
    change_day=pd.Timestamp('2024-07-01')
    daily.loc[daily.date.ge(change_day),'pm25']=1000.
    weather.loc[weather.date.ge(change_day),'wind_speed_mean_ms']=1000.
    _,changed=features(daily,weather)
    pd.testing.assert_frame_equal(original.loc[:change_day],changed.loc[:change_day])
    assert original.loc[change_day,'pm_lag_1']==pytest.approx(synthetic()[0].set_index('date').loc[change_day-pd.Timedelta(days=1),'pm25'])


def test_selected_parameter_and_ordinary_cutoff_do_not_use_final_test():
    daily,weather=synthetic()
    base,_=evaluate(daily,weather,fit_end='2022-12-31',validation_end='2023-12-31',test_end='2024-12-31')
    daily.loc[daily.date.dt.year.eq(2024),'pm25']*=3.
    changed,_=evaluate(daily,weather,fit_end='2022-12-31',validation_end='2023-12-31',test_end='2024-12-31')
    assert changed['selected_alpha']==base['selected_alpha']
    assert changed['validation_trials']==base['validation_trials']
    assert changed['ordinary_cutoff_ug_m3']==base['ordinary_cutoff_ug_m3']
    assert changed['metrics']!=base['metrics']
    assert not base['production_enabled'] and not base['input_availability_verified']
