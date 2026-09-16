import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline import model_reliability as mr


def example():
    dates = pd.date_range('2022-01-01', periods=365)
    x = pd.DataFrame({'sgg_code': '11110', 'date': dates, 'pm25': np.arange(365) % 50})
    for c in mr.STATE_COLS:
        x[c] = 1.
    prediction = {'base': np.full(365, 20.), 'mixture': np.full(365, 30.),
                  'probability': np.full(365, .3),
                  'quantiles': np.tile([5., 10., 30., 40.], (365, 1))}
    return x, prediction


def test_cqr_inference_never_uses_evaluation_target_or_groups_on_it():
    x, prediction = example()
    cal = mr.calibrate(x, prediction, 'base', 'cqr_season_risk')
    assert all(not x['groups'] for x in cal['levels'].values())  # sparse groups use global
    test = x.assign(date=x.date + pd.DateOffset(years=1))
    first = mr.intervals(test, prediction, cal)
    second = mr.intervals(test.drop(columns='pm25'), prediction, cal)
    pd.testing.assert_frame_equal(first, second)
    third = mr.intervals(test.assign(pm25=99999.), prediction, cal)
    pd.testing.assert_frame_equal(first, third)
    assert (first.lower_95 <= first.lower_90).all()
    assert (first.upper_95 >= first.upper_90).all()
    with pytest.raises(ValueError, match='strictly after'):
        mr.intervals(x, prediction, cal)


def test_feature_allowlist_excludes_post_issue_observation_and_weather():
    assert not set(mr.COLUMNS) & {'pm25', 'pm_lag1', 'state_pm_late6_lag1', 'temperature_2m_c', 'pm_upwind_lag1'}
    assert len(mr.COLUMNS) == len(set(mr.COLUMNS))


def test_better_interval_score_does_not_override_high_pm_coverage_guard():
    def record(score, coverage):
        return {'point': {'rmse': 5., 'mae': 3.}, 'high_point': {'bias': -5.},
            'intervals': {'95': {'overall': {'coverage': .95, 'mean_interval_score': score},
             'high_pm': {'coverage': coverage}, 'seasons': {s: {'coverage': .95} for s in set(mr.SEASONS.values())}}}}
    folds = {}
    for year in ['2023', '2024']:
        folds[year] = {'base_scaled': record(20, .8), 'base_cqr': record(10, .7),
                      'base_cqr_season_risk': record(19, .85),
                      'mixture_cqr_season_risk': record(18, .85)}
        folds[year]['mixture_cqr_season_risk']['point']['rmse'] = 5.1
    result = mr.select(folds)
    assert result['selected_key'] == 'base_cqr_season_risk'
    assert 'base_cqr' not in result['interval_eligible']
    assert not result['mixture_passed_development_guards']
