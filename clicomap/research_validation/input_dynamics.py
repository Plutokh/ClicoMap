"""Calendar-aligned input associations and chronological multivariate hindcasts.

These models describe conditional predictive relationships, not interventions.
No policy-response, transport, mortality or fiscal coefficient is learned here.
"""
from dataclasses import dataclass
import numpy as np
import pandas as pd

from .policy_reliability import metrics, interval_radius

VERSION = 'input_dynamics_v1'
FIELDS = ('pm25', 'wind_speed_mean_ms', 'pblh_m', 'precipitation_mm',
          'temperature_2m_c', 'dewpoint_temperature_2m_c', 'u10_ms', 'v10_ms')
LABELS = dict(zip(FIELDS, ['PM2.5', '풍속', '대기 혼합 높이', '강수량', '기온', '이슬점', '동서 바람 u', '남북 바람 v']))
UNITS = dict(zip(FIELDS, ['µg/m³', 'm/s', 'm', 'mm/일', '°C', '°C', 'm/s', 'm/s']))
ALPHAS = (.1, 1., 10., 100.)
BLOCKS = {'1': (1,), '2': (2,), '3_4': (3, 4), '5_7': (5, 6, 7)}


@dataclass
class CompleteRidge:
    """The same standardized ridge objective on already complete sample blocks.

    No median imputation is needed: all candidates share the explicitly complete
    calendar sample. Keep array operations bounded instead of filling each column
    through Pandas for every candidate, target, alpha and regional fold.
    """
    columns: list
    mean: np.ndarray
    scale: np.ndarray
    coefficient: np.ndarray

    @classmethod
    def fit(cls, x, y, alpha):
        values = x.to_numpy(dtype=float)
        if not np.isfinite(values).all() or not np.isfinite(np.asarray(y)).all():
            raise ValueError('Complete finite ridge samples required')
        mean, scale = values.mean(axis=0), values.std(axis=0)
        scale[scale < 1e-10] = 1.
        z = np.column_stack([np.ones(len(values)), (values-mean)/scale])
        penalty = np.eye(z.shape[1])*alpha; penalty[0,0] = 0.
        return cls(list(x), mean, scale, np.linalg.solve(z.T@z+penalty, z.T@np.asarray(y)))

    def predict(self, x):
        values = x[self.columns].to_numpy(dtype=float)
        if not np.isfinite(values).all():
            raise ValueError('Complete finite ridge query required')
        z = (values-self.mean)/self.scale
        if self.coefficient.ndim == 2:
            return self.coefficient[0] + z @ self.coefficient[1:]
        return self.coefficient[0] + (z*self.coefficient[1:]).sum(axis=1)


def calendar_panel(frame):
    """One region; shifting a row must always mean shifting exactly one day."""
    frame = frame.copy(deep=True)
    frame['date'] = pd.to_datetime(frame.date)
    if frame.date.isna().any() or frame.date.duplicated().any():
        raise ValueError('Unique valid calendar dates required')
    if 'sgg_code' in frame and frame.sgg_code.nunique() != 1:
        raise ValueError('Analyze one region at a time')
    if frame.empty or frame.date.dt.tz is not None or not frame.date.eq(frame.date.dt.normalize()).all():
        raise ValueError('Nonempty timezone-naive KST daily calendar required')
    fields = [f for f in FIELDS if f in frame and frame[f].notna().any()]
    if len(fields) < 2 or 'pm25' not in fields:
        raise ValueError('PM2.5 and at least one measured weather variable required')
    out = frame.set_index('date')[fields].apply(pd.to_numeric, errors='coerce').replace([np.inf, -np.inf], np.nan)
    return out.reindex(pd.date_range(out.index.min(), out.index.max(), name='date'))


def calendar_controls(index):
    phase = 2 * np.pi * (index.dayofyear - 1) / 365.25
    x = pd.DataFrame(index=index)
    for harmonic in (1, 2):
        x[f'sin_{harmonic}'] = np.sin(phase * harmonic)
        x[f'cos_{harmonic}'] = np.cos(phase * harmonic)
    for day in range(1, 7):
        x[f'weekday_{day}'] = (index.dayofweek == day).astype(float)
    x['trend'] = (index - pd.Timestamp('2018-01-01')).days / 365.25
    return x


def remove_calendar(values, fit_end='2023-12-31'):
    """Fit each variable's seasonal/trend/weekday adjustment on past data only."""
    c = np.column_stack([np.ones(len(values)), calendar_controls(values.index)])
    residual = values.copy()
    fit = values.index <= pd.Timestamp(fit_end)
    for field in values:
        good = values[field].notna().to_numpy() & fit
        if good.sum() < 365:
            residual[field] = np.nan
            continue
        coefficient = np.linalg.lstsq(c[good], values[field].to_numpy()[good], rcond=None)[0]
        residual[field] = values[field] - c @ coefficient
        if residual.loc[fit, field].std() < 1e-10 * max(1., values.loc[fit, field].std()):
            residual[field] = np.nan
    return residual


def associations(values, fit_end='2023-12-31', max_lag=7, min_pairs=90):
    """X(t-lag) vs Y(t); no pooling regions or imputing missing days."""
    if not 1 <= max_lag <= 30:
        raise ValueError('Lag window must be 1..30 days')
    adjusted = remove_calendar(values, fit_end)
    rows = []
    variants = {'raw_pearson': values, 'raw_spearman': values,
                'calendar_adjusted': adjusted, 'daily_difference': values.diff()}
    # Pairwise matrices retain the actual denominator for every cell.
    for method, frame in variants.items():
        for lag in range(1 if method.startswith('raw_') else max_lag + 1):
            shifted = frame.shift(lag)
            joined = pd.concat([shifted.add_prefix('x:'), frame.add_prefix('y:')], axis=1)
            corr = joined.corr(min_periods=min_pairs, method='spearman' if method == 'raw_spearman' else 'pearson')
            finite_x, finite_y = shifted.notna().to_numpy(dtype=int), frame.notna().to_numpy(dtype=int)
            counts = finite_x.T @ finite_y
            for i, predictor in enumerate(frame):
                for j, target in enumerate(frame):
                    r = corr.loc['x:' + predictor, 'y:' + target]
                    rows.append(dict(method=method, lag_days=lag, predictor=predictor, target=target,
                        n=int(counts[i, j]), correlation=float(r) if pd.notna(r) else None))
    return pd.DataFrame(rows)


def lag_design(values, mode='distributed'):
    x = calendar_controls(values.index)
    if mode == 'distributed':
        blocks = BLOCKS
    elif mode in ('joint_1', 'joint_3', 'joint_7'):
        blocks = {str(i): (i,) for i in range(1, int(mode.split('_')[1]) + 1)}
    else:
        raise ValueError('Unknown multivariate lag design')
    for field in values:
        for label, lags in blocks.items():
            shifted = pd.concat([values[field].shift(lag) for lag in lags], axis=1)
            x[f'{field}@{label}'] = shifted.mean(axis=1).where(shifted.notna().all(axis=1))
    return x


def conditional_pm_coefficients(values, fit_end='2023-12-31', hac_days=14):
    """OLS block-lag association, pointwise normal HAC intervals on real dates.

    Missing calendar days have zero score contributions, so nonconsecutive valid
    rows are never treated as consecutive days by the sandwich covariance.
    """
    x = lag_design(values)
    good = (values.index <= pd.Timestamp(fit_end)) & x.notna().all(axis=1) & values.pm25.notna()
    if good.sum() < 365:
        raise ValueError('At least 365 complete dates required for conditional coefficients')
    z = np.column_stack([np.ones(len(x)), x.to_numpy()])
    valid = z[good]
    rank = np.linalg.matrix_rank(valid)
    coef = np.linalg.lstsq(valid, values.pm25.loc[good], rcond=None)[0]
    bread = np.linalg.pinv(valid.T @ valid)
    score = np.zeros_like(z)
    score[good] = valid * (values.pm25.loc[good].to_numpy() - valid @ coef)[:, None]
    meat = score.T @ score
    for lag in range(1, hac_days + 1):
        cross = score[lag:].T @ score[:-lag]
        meat += (1 - lag / (hac_days + 1)) * (cross + cross.T)
    covariance = bread @ meat @ bread * good.sum() / (good.sum() - rank)
    sd = np.sqrt(np.maximum(0., np.diag(covariance)))
    standardized = valid[:, 1:].std(axis=0)
    condition = float(np.linalg.cond(np.column_stack([np.ones(len(valid)),
        (valid[:, 1:] - valid[:, 1:].mean(axis=0)) / np.where(standardized > 1e-10, standardized, 1)])))
    rows = []
    for i, name in enumerate(x, start=1):
        if '@' not in name:
            continue
        field, block = name.split('@')
        estimable = rank == valid.shape[1]
        rows.append(dict(predictor=field, target='pm25', lag_block=block,
            coefficient=float(coef[i]) if estimable else None,
            low_95=float(coef[i] - 1.95996398454 * sd[i]) if estimable else None,
            high_95=float(coef[i] + 1.95996398454 * sd[i]) if estimable else None,
            n=int(good.sum()), fit_end=fit_end, hac_days=hac_days, full_rank=estimable,
            standardized_design_condition=condition, predictor_unit=UNITS[field], target_unit='µg/m³',
            interpretation='conditional_association_per_one_unit_block_mean_not_causal'))
    return pd.DataFrame(rows)


def multivariate_hindcast(values, test_year=2025):
    """Own lags versus joint lags; select before calibration and later-year test.

    Every input is at least one day old. Same complete 7-day history is used by
    all candidates and targets, avoiding candidate-dependent evaluation samples.
    """
    designs = {name: lag_design(values, name) for name in ('joint_1', 'joint_3', 'joint_7', 'distributed')}
    c = list(calendar_controls(values.index))
    complete = designs['joint_7'].notna().all(axis=1) & values.notna().all(axis=1)
    year = values.index.year
    fit = complete & (year <= test_year - 3)
    selection = complete & (year == test_year - 2)
    calibration = complete & (year == test_year - 1)
    test = complete & (year == test_year)
    if fit.sum() < 365 or min(selection.sum(), calibration.sum(), test.sum()) < 90:
        raise ValueError('Chronological fit/select/calibration/test has insufficient complete days')
    scores, predictions, selection_rows, coefficients = [], [], [], []
    shared = {}
    def fitted(name, x, target, alpha, refit=False):
        mask = fit | selection if refit else fit
        if name == 'own_history':
            return CompleteRidge.fit(x.loc[mask], values.loc[mask, target], alpha)
        key = (name, alpha, refit)
        if key not in shared:
            shared[key] = CompleteRidge.fit(x.loc[mask], values.loc[mask], alpha)
        model = shared[key]
        position = list(values).index(target)
        return CompleteRidge(model.columns, model.mean, model.scale, model.coefficient[:, position])
    for target in values:
        own = designs['joint_7'][c + [f'{target}@{lag}' for lag in range(1, 8)]]
        candidates = {'own_history': own, **designs}
        trials = []
        for name, x in candidates.items():
            attempts = []
            for alpha in ALPHAS:
                model = fitted(name, x, target, alpha)
                attempts.append((metrics(values.loc[selection, target], model.predict(x.loc[selection]))['mae'], alpha))
            error, alpha = min(attempts)
            trials.append(dict(model=name, alpha=alpha, selection_mae=error))
        winner = min(trials, key=lambda row: (row['selection_mae'], row['model']))
        selection_rows.append(dict(target=target, test_year=test_year, selected_model=winner['model'],
            alpha=winner['alpha'], fit_days=int(fit.sum()), selection_days=int(selection.sum()),
            calibration_days=int(calibration.sum()), test_days=int(test.sum())))
        for trial in trials:
            name = trial['model']; x = candidates[name]
            model = fitted(name, x, target, trial['alpha'], refit=True)
            p = model.predict(x.loc[test]); cal = model.predict(x.loc[calibration])
            if target in ('pm25', 'wind_speed_mean_ms', 'pblh_m', 'precipitation_mm'):
                p, cal = np.maximum(0., p), np.maximum(0., cal)
            radius = interval_radius(values.loc[calibration, target] - cal)
            lower, upper = p - radius, p + radius
            if target in ('pm25', 'wind_speed_mean_ms', 'pblh_m', 'precipitation_mm'):
                lower = np.maximum(0., lower)
            row = dict(target=target, test_year=test_year, model=name, group='all', selected_model=winner['model'],
                       alpha=trial['alpha'], **metrics(values.loc[test, target], p, lower, upper))
            scores.append(row)
            if name == winner['model']:
                scores.append(dict(row, model='selected_pretest'))
                for field in values:
                    terms = [i for i, col in enumerate(model.columns) if col.startswith(field + '@')]
                    coefficients.append(dict(target=target, predictor=field, test_year=test_year, model=name,
                        sum_lag_coefficients=float(sum(model.coefficient[i+1]/model.scale[i] for i in terms)),
                        predictor_unit=UNITS[field], target_unit=UNITS[target],
                        note='Conditional fitted response to +1 unit on all included historical days; not an intervention/impulse response.'))
                if target == 'pm25':
                    predictions.append(pd.DataFrame(dict(date=values.index[test], observed=values.loc[test, target],
                        predicted=p, lower=lower, upper=upper, test_year=test_year, model=name)))
        scores.append(dict(target=target, test_year=test_year, model='persistence', selected_model=winner['model'],
            group='all', alpha=None, **metrics(values.loc[test, target], values[target].shift(1).loc[test])))
    return pd.DataFrame(scores), pd.DataFrame(selection_rows), pd.concat(predictions, ignore_index=True), pd.DataFrame(coefficients)
