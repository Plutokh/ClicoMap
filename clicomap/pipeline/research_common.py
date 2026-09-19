"""Shared mechanics; each experiment retains its features and acceptance rules."""
import numpy as np
import pandas as pd
from pathlib import Path

from .common import fingerprint
from .prediction_intervals import corrected_quantile

INTERVAL_COLUMNS = (('90', .9, 1, 2), ('95', .95, 0, 3))


def shared_sources():
    """New experiments record the shared arithmetic, not only their entry point."""
    return {name: fingerprint(Path(__file__).with_name(name))
            for name in ('research_common.py', 'prediction_intervals.py')}


def chronological_split(data, year, *, calibration_observed_only=True, calibration_last_day=None):
    """Train through Y-2, calibrate Y-1, retain every test row in Y.

    Release-aware experiments explicitly pass December 30; the default uses
    the complete calibration year. Preserve keys, ordering and original index.
    """
    years = data.date.dt.year
    train = data.loc[years.lt(year - 1) & data.pm25.notna()].copy()
    calibration = years.eq(year - 1)
    if calibration_observed_only:
        calibration &= data.pm25.notna()
    if calibration_last_day is not None:
        cutoff = pd.Timestamp(calibration_last_day)
        if cutoff.year != year - 1:
            raise ValueError('Calibration cutoff must be in the preceding year')
        calibration &= data.date.le(cutoff)
    cal = data.loc[calibration].copy()
    test = data.loc[years.eq(year)].copy()
    if train.empty or cal.empty or test.empty:
        raise ValueError('Temporal split needs nonempty training, calibration and evaluation periods')
    if train.date.max() >= cal.date.min() or cal.date.max() >= test.date.min():
        raise ValueError('Temporal split overlap')
    return train, cal, test


def cqr_residual(target, quantiles, lower_column, upper_column):
    """Nonnegative CQR expansion scores; never shrink an interval."""
    return np.maximum.reduce([quantiles[:, lower_column] - target,
                              target - quantiles[:, upper_column], np.zeros(len(target))])


def cqr_offsets(target, quantiles):
    return {name: corrected_quantile(cqr_residual(target, quantiles, lo, hi), level)
            for name, level, lo, hi in INTERVAL_COLUMNS}


def require_released_calibration(calibration_end, dates):
    issue = pd.Timestamp(dates.min()).tz_localize('Asia/Seoul') - pd.Timedelta(hours=3)
    released = pd.Timestamp(calibration_end).tz_localize('Asia/Seoul') + pd.Timedelta(days=1, hours=18)
    if released > issue:
        raise ValueError('Calibration outcome not available at first issue')


def nest_intervals(out):
    """Expand 95% bounds to contain 90%; preserve noncontiguous row indices."""
    out['lower_95'] = np.minimum(out.lower_95, out.lower_90)
    out['upper_95'] = np.maximum(out.upper_95, out.upper_90)
    return out


def add_cqr_bounds(out, quantiles, offsets):
    for name, _, lower, upper in INTERVAL_COLUMNS:
        out['lower_' + name] = np.maximum(0, quantiles[:, lower] - offsets[name])
        out['upper_' + name] = quantiles[:, upper] + offsets[name]
    return nest_intervals(out)


def mean_fold_metric(folds, name, *path):
    values = []
    for fold in folds.values():
        value = fold[name]
        for key in path:
            value = value[key]
        values.append(value)
    return float(np.mean(values))
