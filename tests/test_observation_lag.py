import numpy as np
import pandas as pd
import pytest

from clicomap.research_validation.observation_lag import lagged_features, pm_context, target_quantiles


def series():
    return pd.Series(np.arange(140, dtype=float), index=pd.date_range('2024-01-01', periods=140))


@pytest.mark.parametrize('lead', [1, 2, 3])
def test_context_and_features_ignore_unavailable_observations(lead):
    y = series(); target = y.index[110]
    changed = y.copy(); changed.loc[target-pd.Timedelta(days=lead-1):] = 900
    pd.testing.assert_series_equal(lagged_features(y, lead).loc[target], lagged_features(changed, lead).loc[target])
    np.testing.assert_equal(pm_context(y, target, lead), pm_context(changed, target, lead))
    assert pm_context(y, target, lead)[-1] == 110-lead
    assert lagged_features(y, lead).loc[target, 'lag_1'] == 110-lead
    assert lagged_features(y, lead).loc[target, 'weekday_sin'] == pytest.approx(np.sin(2*np.pi*target.dayofweek/7))


def test_calendar_gaps_do_not_move_the_observation_clock():
    y = series().drop(series().index[108]); target = y.index[-30]
    context = pm_context(y, pd.Timestamp('2024-04-20'), 2, 4)
    assert np.isnan(context[-1])  # Apr18 is missing, do not substitute Apr17.
    with pytest.raises(ValueError, match='Reindex'):
        lagged_features(y, 2)


def test_two_step_quantiles_select_target_day_not_first_step():
    q = np.array([[[[1., 2., 3.], [10., 20., 30.]]]])
    np.testing.assert_equal(target_quantiles(q, [.05, .5, .95], 2), [[10., 20., 30.]])
    with pytest.raises(ValueError, match='horizon'):
        target_quantiles(q, [.05, .5, .95], 1)
    with pytest.raises(ValueError, match='level'):
        target_quantiles(q, [.1, .5, .9], 2)


@pytest.mark.parametrize('lead', [0, -1, 1.5, True, 8])
def test_invalid_lead_rejected(lead):
    with pytest.raises(ValueError):
        pm_context(series(), '2024-04-20', lead)


def test_last_available_value_changes_input_but_not_target_calendar():
    y = series(); target = y.index[110]; other = y.copy(); other.iloc[108] += 10
    a, b = lagged_features(y, 2).loc[target], lagged_features(other, 2).loc[target]
    assert b.lag_1-a.lag_1 == 10
    assert a.annual_sin == b.annual_sin
