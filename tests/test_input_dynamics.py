import numpy as np
import pandas as pd
import pytest
from threadpoolctl import threadpool_limits

from clicomap.research_validation.input_dynamics import (
    calendar_panel, associations, lag_design, conditional_pm_coefficients, multivariate_hindcast, CompleteRidge)


def planted_history():
    dates = pd.date_range('2018-01-01', '2025-12-31')
    rng = np.random.default_rng(608)
    wind = pd.Series(rng.normal(5, 1, len(dates)), index=dates)
    pm = 20 + 3 * wind.shift(4) + rng.normal(0, .2, len(dates))
    return pd.DataFrame({'pm25': pm, 'wind_speed_mean_ms': wind}, index=dates)


def test_complete_solver_matches_existing_ridge_on_identical_samples():
    from clicomap.research_validation.policy_reliability import Ridge
    values=planted_history(); x=lag_design(values).dropna(); y=values.loc[x.index,'pm25']
    with threadpool_limits(limits=1):
        reference=Ridge.fit(x,y,10.)
        candidate=CompleteRidge.fit(x,y,10.)
    np.testing.assert_allclose(candidate.coefficient,reference.coefficient,rtol=0,atol=1e-12)
    np.testing.assert_allclose(candidate.predict(x),reference.predict(x),rtol=0,atol=1e-12)
    together=CompleteRidge.fit(x,pd.DataFrame({'a':y,'b':y*2}),10.)
    np.testing.assert_allclose(together.predict(x)[:,0],candidate.predict(x),rtol=0,atol=1e-10)
    np.testing.assert_allclose(together.predict(x)[:,1],candidate.predict(x)*2,rtol=0,atol=1e-10)
    with pytest.raises(ValueError,match='Complete'):
        CompleteRidge.fit(x.assign(trend=np.nan),y,10.)


def test_daily_calendar_preserves_gaps_and_rejects_mixed_keys():
    frame = pd.DataFrame({'date': pd.to_datetime(['2024-01-01', '2024-01-03']),
                          'pm25': [0, 2], 'wind_speed_mean_ms': [1, 3], 'sgg_code': ['11110'] * 2})
    original = frame.copy(deep=True)
    calendar = calendar_panel(frame)
    assert len(calendar) == 3 and calendar.iloc[0].pm25 == 0
    assert pd.isna(lag_design(calendar).iloc[2]['wind_speed_mean_ms@1'])
    assert pd.isna(lag_design(calendar).iloc[2]['wind_speed_mean_ms@3_4'])
    pd.testing.assert_frame_equal(frame, original)
    with pytest.raises(ValueError, match='Unique'):
        calendar_panel(pd.concat([frame, frame.iloc[:1]]))
    with pytest.raises(ValueError, match='one region'):
        calendar_panel(frame.assign(sgg_code=['11110', '11140']))


def test_planted_four_day_relationship_has_correct_direction_and_denominator():
    values = planted_history()
    result = associations(values)
    forward = result.query("method == 'calendar_adjusted' and predictor == 'wind_speed_mean_ms' and target == 'pm25'")
    peak = forward.loc[forward.correlation.abs().idxmax()]
    assert peak.lag_days == 4 and peak.correlation > .99
    assert peak.n == len(values) - 4
    reverse = result.query("method == 'calendar_adjusted' and predictor == 'pm25' and target == 'wind_speed_mean_ms'")
    assert reverse.correlation.abs().max() < .08
    sparse = values.copy(); sparse.iloc[100, 1] = np.nan
    n = associations(sparse).query("method == 'calendar_adjusted' and predictor == 'wind_speed_mean_ms' and target == 'pm25' and lag_days == 4").n.iloc[0]
    assert n == peak.n - 1


def test_constant_inputs_do_not_produce_false_correlations_or_identified_coefficients():
    values = planted_history(); values['wind_speed_mean_ms'] = 5
    result = associations(values)
    assert result.loc[result.predictor.eq('wind_speed_mean_ms'), 'correlation'].isna().all()
    coefficients = conditional_pm_coefficients(values)
    assert not coefficients.full_rank.any() and coefficients.coefficient.isna().all()


def test_coefficient_fit_excludes_future_and_hac_retains_calendar_gaps():
    values = planted_history()
    values.iloc[150:160] = np.nan
    coefficients = conditional_pm_coefficients(values)
    changed = values.copy(); changed.loc['2024-01-01':] *= 100
    pd.testing.assert_frame_equal(coefficients, conditional_pm_coefficients(changed))
    assert coefficients.low_95.notna().all()
    assert coefficients.low_95.le(coefficients.coefficient).all()
    assert coefficients.high_95.ge(coefficients.coefficient).all()
    # A one-unit mean change over both days in 3-4 includes the planted lag-4.
    term = coefficients.query("predictor == 'wind_speed_mean_ms' and lag_block == '3_4'").iloc[0]
    assert 2.5 < term.coefficient < 3.5


def test_pretest_selection_and_response_do_not_use_test_outcomes():
    values = planted_history()
    with threadpool_limits(limits=1):
        scores, selected, daily, response = multivariate_hindcast(values)
        changed = values.copy(); changed.loc['2025-01-01':, 'pm25'] += 40
        _, selected2, _, response2 = multivariate_hindcast(changed)
    pd.testing.assert_frame_equal(selected, selected2)
    pd.testing.assert_frame_equal(response, response2)
    pm = scores.query("target == 'pm25'")
    assert pm.n.nunique() == 1
    assert pm.set_index('model').loc['selected_pretest', 'mae'] < pm.set_index('model').loc['own_history', 'mae'] / 2
    assert daily.test_year.eq(2025).all()
    assert response.target.nunique() == 2 and response.predictor.nunique() == 2
