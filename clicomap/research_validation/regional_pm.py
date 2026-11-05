"""Fixed retrospective regional PM diagnostics; never policy causal effects."""
import numpy as np


def target_quantiles(values, levels, horizon):
    """Select T's step, retaining native values before physical clipping elsewhere."""
    q = np.asarray(values)
    if type(horizon) is not int or horizon not in (1, 2):
        raise ValueError('Only registered horizons1and2 are supported')
    if q.ndim != 4 or q.shape[1:3] != (1, horizon) or q.shape[3] != len(levels):
        raise ValueError('Expected batch, one target, exact horizon, quantiles')
    indices = []
    for probability in (.05, .5, .95):
        match = [i for i, x in enumerate(levels) if abs(float(x) - probability) < 1e-7]
        if len(match) != 1:
            raise ValueError('Missing or repeated quantile')
        indices.append(match[0])
    result = q[:, 0, horizon - 1, :][:, indices].astype(float)
    if not np.isfinite(result).all() or (np.diff(result, axis=1) < -1e-5).any():
        raise ValueError('Nonfinite or unordered native quantiles')
    return result


def calibrated(raw, calibration_start='2024-07-01', calibration_end='2024-12-31'):
    """Replay nonnegative split CQR, separately for each region/model/horizon."""
    import pandas as pd
    from .pm_autoregressive import padding
    required = {'region', 'date', 'model', 'horizon', 'split', 'observed', 'q05', 'q50', 'q95'}
    if not required <= set(raw) or raw.duplicated(['region', 'date', 'model', 'horizon']).any():
        raise ValueError('Invalid or duplicated raw forecasts')
    if not raw.split.isin(['calibration', 'evaluation']).all():
        raise ValueError('Unknown split')
    if not pd.api.types.is_datetime64_any_dtype(raw.date):
        raise ValueError('Expected calendar dates')
    values = raw[['observed', 'q05', 'q50', 'q95']].to_numpy(float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError('Finite nonnegative physical values required')
    if (raw.loc[raw.split.eq('calibration'), 'date'].lt(calibration_start).any()
            or raw.loc[raw.split.eq('calibration'), 'date'].gt(calibration_end).any()
            or raw.loc[raw.split.eq('evaluation'), 'date'].le(calibration_end).any()):
        raise ValueError('Overlapping or invalid calibration/evaluation periods')
    ledger, adjustments = [], []
    for (region, model, horizon), group in raw.groupby(['region', 'model', 'horizon'], sort=True):
        cal = group.loc[group.split.eq('calibration')]
        evaluation = group.loc[group.split.eq('evaluation')].copy()
        radius = padding(cal.observed, cal[['q05', 'q50', 'q95']].min(axis=1), cal[['q05', 'q50', 'q95']].max(axis=1))
        evaluation['predicted'] = evaluation.q50
        evaluation['lower'] = (evaluation[['q05', 'q50', 'q95']].min(axis=1) - radius).clip(lower=0)
        evaluation['upper'] = evaluation[['q05', 'q50', 'q95']].max(axis=1) + radius
        ledger.append(evaluation.drop(columns=['q05', 'q50', 'q95', 'split']))
        adjustments.append(dict(region=region, model=model, horizon=int(horizon), n=len(cal), padding=radius))
    return pd.concat(ledger, ignore_index=True), adjustments


def validate_pairs(ledger, models):
    """Paired target dates/labels, including physical and calendar-gap invariants."""
    if ledger.empty or ledger.duplicated(['region', 'date', 'model', 'horizon']).any():
        raise ValueError('Empty or duplicate evaluation ledger')
    values = ledger[['observed', 'previous', 'training_p80', 'predicted', 'lower', 'upper']].to_numpy(float)
    if (not np.isfinite(values).all() or (values < 0).any()
            or ledger.lower.gt(ledger.predicted).any() or ledger.predicted.gt(ledger.upper).any()):
        raise ValueError('Invalid physical forecasts')
    for horizon, group in ledger.groupby('horizon'):
        expected = None
        actual_models = set(group.model)
        expected_models = set(models) | ({'selected_weather'} if horizon == 1 else set())
        if actual_models != expected_models:
            raise ValueError('Missing/unexpected method at this horizon')
        for _, part in group.groupby('model'):
            keys = part[['region', 'date', 'period', 'observed', 'previous', 'training_p80']].sort_values(['region', 'date']).reset_index(drop=True)
            if expected is None:
                expected = keys
            elif not expected.equals(keys):
                raise ValueError('Different paired targets or labels')
    left = ledger.loc[ledger.horizon.eq(1) & ledger.model.eq(models[0])]
    right = ledger.loc[ledger.horizon.eq(2) & ledger.model.eq(models[0])]
    fields = ['region', 'date', 'observed', 'previous', 'training_p80']
    if not left[fields].sort_values(['region', 'date']).reset_index(drop=True).equals(right[fields].sort_values(['region', 'date']).reset_index(drop=True)):
        raise ValueError('Horizons must evaluate the same target days')


def masks(frame):
    return dict(all=np.ones(len(frame), dtype=bool), high35=frame.observed.gt(35),
                P80=frame.observed.gt(frame.training_p80),
                onset35=frame.observed.gt(35) & frame.previous.le(35))


def scores(frame):
    """Empty event subsets remain explicit; they are never scored as zero error."""
    n = len(frame)
    if not n:
        return dict(n=0, dates=0, mae=None, rmse=None, bias=None, under_rate=None,
                    coverage=None, hits=0, width=None, interval_score=None)
    y = frame.observed.to_numpy(float)
    center = frame.predicted.to_numpy(float)
    lo, hi = frame.lower.to_numpy(float), frame.upper.to_numpy(float)
    if not np.isfinite([y, center, lo, hi]).all() or (lo < 0).any() or (lo > center).any() or (center > hi).any():
        raise ValueError('Invalid forecast interval')
    error = center - y
    hit = (lo <= y) & (y <= hi)
    return dict(n=n, dates=int(frame.date.nunique()), mae=float(np.abs(error).mean()),
                rmse=float(np.sqrt(np.mean(error ** 2))), bias=float(error.mean()),
                under_rate=float((error < 0).mean()), coverage=float(hit.mean()), hits=int(hit.sum()),
                width=float((hi - lo).mean()),
                interval_score=float(np.mean(hi - lo + 20 * np.maximum(lo - y, 0) + 20 * np.maximum(y - hi, 0))))


def alerts(frame, rule):
    """Threshold decisions, not probabilities, health benefits, or causal effects."""
    if rule not in ('point_gt35', 'upper_gt35') or frame.empty:
        raise ValueError('Nonempty evaluation and registered alert rule required')
    observed = frame.observed.gt(35)
    issued = frame.predicted.gt(35) if rule == 'point_gt35' else frame.upper.gt(35)
    tp, fn = int((issued & observed).sum()), int((~issued & observed).sum())
    fp, tn = int((issued & ~observed).sum()), int((~issued & ~observed).sum())
    onset = observed & frame.previous.le(35)
    return dict(n=len(frame), dates=int(frame.date.nunique()), tp=tp, fn=fn, fp=fp, tn=tn,
                observed_events=tp + fn, issued=tp + fp,
                recall=tp / (tp + fn) if tp + fn else None,
                precision=tp / (tp + fp) if tp + fp else None,
                false_positive_rate=fp / (fp + tn) if fp + tn else None,
                onset_n=int(onset.sum()), onset_dates=int(frame.loc[onset, 'date'].nunique()),
                onset_misses=int((onset & ~issued).sum()),
                high_dates=int(frame.loc[observed, 'date'].nunique()))


def decision_frontier(records):
    """Costs are a ratio sensitivity only: FP + missed-event-cost-ratio * FN."""
    output = []
    for ratio in (1, 5, 10, 25, 100):
        costs = [(r['fp'] + ratio * r['fn'], r['model'], r['rule']) for r in records]
        best = min(x[0] for x in costs)
        output.append(dict(missed_to_false_alarm_cost_ratio=ratio, minimum_loss=best,
                           tied_options=[dict(model=m, rule=r) for loss, m, r in costs if loss == best]))
    return output
