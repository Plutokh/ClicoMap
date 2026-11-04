"""Target-date preserving PM input availability contracts (research only)."""
import numpy as np

CALENDAR = ('annual_sin', 'annual_cos', 'weekday_sin', 'weekday_cos')


def horizon(value):
    if type(value) is not int or not 1 <= value <= 7:
        raise ValueError('Expected an integer observation horizon from1to7 days')
    return value


def lagged_features(series, lead):
    """At target T, observations stop at T-lead; calendar still describes T."""
    from .pm_autoregressive import features
    horizon(lead)
    original = features(series)
    result = original.shift(lead - 1)
    result.loc[:, list(CALENDAR)] = original.loc[:, list(CALENDAR)]
    return result


def pm_context(series, target, lead, window=96):
    import pandas as pd
    horizon(lead)
    if type(window) is not int or window < 1:
        raise ValueError('Positive calendar context length required')
    if not isinstance(series.index, pd.DatetimeIndex) or series.index.has_duplicates or not series.index.is_monotonic_increasing:
        raise ValueError('Expected sorted unique calendar observations')
    target = pd.Timestamp(target)
    if target.tz is not None or target != target.normalize():
        raise ValueError('Expected a timezone-free KST calendar date')
    end = target - pd.Timedelta(days=lead)
    dates = pd.date_range(end - pd.Timedelta(days=window - 1), end)
    values = series.reindex(dates).to_numpy(dtype=float)
    if np.isinf(values).any() or (values[np.isfinite(values)] < 0).any():
        raise ValueError('Invalid PM observations')
    return values


def target_quantiles(values, levels, lead):
    """Never label step1 as T when the latest observation is T-2."""
    horizon(lead)
    q = np.asarray(values)
    if q.ndim != 4 or q.shape[1] != 1 or q.shape[2] != lead or q.shape[3] != len(levels):
        raise ValueError('Expected batch, one target, exact requested horizon, quantiles')
    indices = []
    for probability in (.05, .5, .95):
        match = [i for i, level in enumerate(levels) if abs(float(level) - probability) < 1e-7]
        if len(match) != 1:
            raise ValueError('Required quantile level missing or duplicated')
        indices.append(match[0])
    selected = q[:, 0, lead - 1, :][:, indices].astype(float)
    if not np.isfinite(selected).all() or (selected < 0).any() or (np.diff(selected, axis=1) < -1e-5).any():
        raise ValueError('Invalid target-date quantiles')
    return selected
