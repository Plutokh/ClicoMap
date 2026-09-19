import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline.research_common import (add_cqr_bounds, chronological_split, cqr_offsets,
    mean_fold_metric, require_released_calibration)


def test_split_preserves_missing_test_rows_indices_and_explicit_release_cutoff():
    frame = pd.DataFrame({'date': pd.to_datetime(['2022-01-01', '2022-03-01', '2023-01-01',
        '2023-12-30', '2023-12-31', '2024-02-29', '2024-03-01']),
        'pm25': [20., np.nan, 10., np.nan, 15., 40., np.nan]}, index=[5, 7, 12, 18, 25, 30, 40])
    train, cal, test = chronological_split(frame, 2024)
    assert train.index.tolist() == [5]
    assert cal.index.tolist() == [12, 25]
    assert test.index.tolist() == [30, 40] and pd.isna(test.loc[40, 'pm25'])
    _, released, _ = chronological_split(frame, 2024, calibration_observed_only=False,
                                          calibration_last_day='2023-12-30')
    assert released.index.tolist() == [12, 18]
    with pytest.raises(ValueError, match='preceding year'):
        chronological_split(frame, 2024, calibration_last_day='2024-01-01')
    with pytest.raises(ValueError, match='nonempty'):
        chronological_split(frame, 2025)


def test_cqr_offsets_match_independent_rank_and_preserve_nested_bounds():
    y = np.tile([0., 5., 20., 90.], 10)
    q = np.tile([2., 4., 10., 15.], (len(y), 1))
    offsets = cqr_offsets(y, q)
    for name, level, low, high in [('90', .9, 1, 2), ('95', .95, 0, 3)]:
        residual = sorted(max(q[i, low] - value, value - q[i, high], 0) for i, value in enumerate(y))
        rank = min(len(y), int(np.ceil((len(y) + 1) * level)))
        assert offsets[name] == residual[rank - 1]
    index = list(range(4, 4 * len(y) + 1, 4))
    out = add_cqr_bounds(pd.DataFrame(index=index), q, {'90': 20., '95': 1.})
    assert out.index.tolist() == index
    assert out.lower_95.ge(0).all()
    assert out.lower_95.le(out.lower_90).all() and out.upper_95.ge(out.upper_90).all()
    with pytest.raises(ValueError, match='Too few'):
        cqr_offsets(y[:4], q[:4])


def test_release_gate_and_fold_metric_are_explicit():
    dates = pd.Series(pd.to_datetime(['2025-01-01', '2025-01-02']))
    require_released_calibration('2024-12-30', dates)
    with pytest.raises(ValueError, match='not available'):
        require_released_calibration('2024-12-31', dates)
    assert mean_fold_metric({'2023': {'a': {'point': {'rmse': 6.}}},
                             '2024': {'a': {'point': {'rmse': 4.}}}}, 'a', 'point', 'rmse') == 5.
