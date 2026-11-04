"""Past-only windows/point features cannot use a target or future observation."""
import numpy as np
import pandas as pd
import pytest
from scripts.research.compare_pm_only_seasons import past_windows, statistical_points


def test_window_keeps_gaps_and_excludes_target_and_future():
    values = np.arange(120, dtype=float); values[50] = np.nan
    expected = past_windows(values, [100])
    values[100:] = 99999
    np.testing.assert_array_equal(expected, past_windows(values, [100]))
    assert expected.shape == (1,96) and expected[0,-1] == 99 and np.isnan(expected[0,46])


def test_point_features_use_only_the_past_and_weekly_fallback_is_explicit():
    series = pd.Series(np.arange(20, dtype=float)); series.iloc[3] = np.nan
    before = statistical_points(series)
    series.iloc[10:] = 99999
    after = statistical_points(series)
    pd.testing.assert_series_equal(before.loc[10], after.loc[10])
    assert before.loc[10,'weekly'] == before.loc[10,'persistence'] == 9
    assert np.isnan(before.loc[4,'persistence'])


@pytest.mark.parametrize('indices', [[95], [120], [], [[100]]])
def test_invalid_context_indices_are_rejected(indices):
    with pytest.raises(ValueError): past_windows(np.arange(120), indices)
