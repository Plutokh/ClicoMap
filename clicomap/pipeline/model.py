"""Forecastable baseline and two-way fixed-effect diagnostic regression.

No policy coefficient is promoted to validated merely because OLS can be fitted.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm
import warnings

from .common import DATA, WEATHER_COLUMNS, daily_dates, require_columns, validate_keys


def calendar_features(frame, origin, weather_columns=None):
    dates = pd.to_datetime(frame.date)
    # Calendar terms are known in the future; unseen date dummies are not.
    t = (dates - pd.Timestamp(origin)).dt.days.astype(float) / 365.25
    design = frame[WEATHER_COLUMNS if weather_columns is None else weather_columns].astype(float).copy()
    design['trend_years'] = t
    for k in (1, 2, 3):
        design[f'sin{k}'] = np.sin(2 * np.pi * k * dates.dt.dayofyear / 365.25)
        design[f'cos{k}'] = np.cos(2 * np.pi * k * dates.dt.dayofyear / 365.25)
    design['weekend'] = (dates.dt.dayofweek >= 5).astype(float)
    return design


class ForecastBaseline:
    """Within-region OLS slopes + region intercept; train-only standardization."""
    def __init__(self, weather_columns=None):
        self.requested_weather_columns = WEATHER_COLUMNS if weather_columns is None else list(weather_columns)

    def fit(self, frame):
        require_columns(frame, ['sgg_code', 'date', 'pm25', *self.requested_weather_columns])
        validate_keys(frame)
        daily_dates(frame.date)
        self.weather_columns = list(self.requested_weather_columns)
        if 'pblh_m' in self.weather_columns and frame.pblh_m.isna().all():
            if 'source_weather' in frame and not frame.source_weather.eq('KMA ASOS').all():
                raise ValueError('Only ASOS training may omit PBLH')
            self.weather_columns.remove('pblh_m')
        if frame.sgg_code.nunique() < 2 or len(frame) < 100:
            raise ValueError('Insufficient regions/observations')
        if not np.isfinite(frame[['pm25', *self.weather_columns]].to_numpy(float)).all():
            raise ValueError('Nonfinite training data')
        if frame.pm25.lt(0).any():
            raise ValueError('Training PM must be nonnegative')
        self.origin = str(pd.to_datetime(frame.date).min().date())
        self.train_end = str(pd.to_datetime(frame.date).max().date())
        self.weather_min = frame[self.weather_columns].min()
        self.weather_max = frame[self.weather_columns].max()
        x = calendar_features(frame, self.origin, self.weather_columns)
        self.center, self.scale = x.mean(), x.std().replace(0, 1)
        x = (x - self.center) / self.scale
        xw = x - x.groupby(frame.sgg_code).transform('mean')
        y = frame.pm25
        yw = y - y.groupby(frame.sgg_code).transform('mean')
        if np.linalg.matrix_rank(xw.to_numpy()) < xw.shape[1]:
            raise ValueError('Baseline features are collinear after region demeaning')
        self.fit_result = sm.OLS(yw.to_numpy(float), xw.to_numpy(float)).fit(
            cov_type='cluster', cov_kwds={'groups': pd.factorize(frame.sgg_code)[0]})
        self.coefficients = pd.Series(self.fit_result.params, index=x.columns)
        residual = y - x.dot(self.coefficients)
        self.intercepts = residual.groupby(frame.sgg_code).mean()
        self.global_intercept = float(residual.mean())
        return self

    def predict(self, frame, allow_unseen=False):
        result = self.predict_diagnostics(frame, allow_unseen=allow_unseen)
        if (result.weather_out_of_range | result.negative_prediction).any():
            warnings.warn('OLS has out-of-training-range weather or negative predictions; '
                          'use predict_diagnostics and do not treat these as supported concentrations.',
                          RuntimeWarning, stacklevel=2)
        return result.prediction

    def predict_diagnostics(self, frame, allow_unseen=False):
        """Keep raw predictions for honest scoring; flag, never silently clip/select them."""
        require_columns(frame, ['sgg_code', 'date', *self.weather_columns])
        validate_keys(frame)
        daily_dates(frame.date)
        if not np.isfinite(frame[self.weather_columns].to_numpy(float)).all():
            raise ValueError('Nonfinite prediction weather')
        x = (calendar_features(frame, self.origin, self.weather_columns) - self.center) / self.scale
        alpha = frame.sgg_code.map(self.intercepts)
        if alpha.isna().any() and not allow_unseen:
            raise ValueError('Unseen regions need explicit spatial-holdout mode')
        prediction = alpha.fillna(self.global_intercept) + x.dot(self.coefficients)
        if not np.isfinite(prediction).all():
            raise ValueError('Nonfinite model prediction')
        weather = frame[self.weather_columns]
        outside = (weather.lt(self.weather_min) | weather.gt(self.weather_max)).any(axis=1)
        return pd.DataFrame({'prediction': prediction, 'unseen_region': alpha.isna(),
                             'weather_out_of_range': outside, 'negative_prediction': prediction.lt(0),
                             'prediction_supported': ~alpha.isna() & ~outside & prediction.ge(0)})

    def artifact(self):
        return {'model_type': 'region_FE_calendar_weather_OLS', 'schema_version': 2, 'origin': self.origin,
                'train_end': self.train_end, 'weather_min': self.weather_min.to_dict(),
                'weather_max': self.weather_max.to_dict(),
                'weather_columns': self.weather_columns,
                'center': self.center.to_dict(), 'scale': self.scale.to_dict(),
                'coefficients': self.coefficients.to_dict(), 'intercepts': self.intercepts.to_dict(),
                'global_intercept': self.global_intercept,
                'policy_effect_validated': False, 'forecast_requires_weather': True,
                'prediction_contract': 'Raw OLS; check negative_prediction, weather_out_of_range and unseen_region. '
                                       'Marginal training ranges are not a validated applicability domain.'}

    @classmethod
    def from_artifact(cls, artifact):
        if artifact.get('schema_version') != 2 or artifact.get('model_type') != 'region_FE_calendar_weather_OLS':
            raise ValueError('Unsupported baseline artifact')
        obj = cls(artifact['weather_columns'])
        obj.weather_columns = list(artifact['weather_columns'])
        for key in ['origin', 'train_end', 'global_intercept']:
            setattr(obj, key, artifact[key])
        for key in ['center', 'scale', 'coefficients', 'intercepts', 'weather_min', 'weather_max']:
            values = pd.Series(artifact[key], dtype=float)
            if not np.isfinite(values).all():
                raise ValueError('Nonfinite model artifact')
            setattr(obj, key, values)
        if (obj.scale <= 0).any() or not np.isfinite(obj.global_intercept):
            raise ValueError('Invalid model standardization/intercept')
        expected = [*obj.weather_columns, 'trend_years', 'sin1', 'cos1', 'sin2', 'cos2', 'sin3', 'cos3', 'weekend']
        if any(list(getattr(obj, key).index) != expected for key in ['center', 'scale', 'coefficients']):
            raise ValueError('Model feature order mismatch')
        if any(list(getattr(obj, key).index) != obj.weather_columns for key in ['weather_min', 'weather_max']):
            raise ValueError('Model weather range mismatch')
        if (obj.weather_min > obj.weather_max).any():
            raise ValueError('Invalid model weather ranges')
        return obj


def scores(y, predicted):
    y, predicted = np.asarray(y, dtype=float), np.asarray(predicted, dtype=float)
    if y.ndim != 1 or y.shape != predicted.shape or not len(y) or not np.isfinite([y, predicted]).all():
        raise ValueError('Scores require equally sized, nonempty finite vectors')
    error = y - predicted
    return {'rmse': float(np.sqrt(np.mean(error**2))), 'mae': float(np.mean(np.abs(error))),
            'bias': float(np.mean(-error)), 'n': len(error)}


def train_baseline(path, test_year=2025):
    from .baseline_validation import evaluate_baseline
    return evaluate_baseline(path, test_year, DATA / 'models' / 'baseline')


def two_way_fit(frame, features, outcome='pm25'):
    """Alternating projections support unbalanced panels; absorbed columns fail fast.

    Use for association/event-study diagnostics only. A date-common LRTT series
    is absorbed by date effects and must NOT be added as a separate regressor.
    """
    require_columns(frame, ['sgg_code', 'date', outcome, *features])
    validate_keys(frame)
    values = frame[[outcome, *features]].astype(float)
    if not np.isfinite(values.to_numpy()).all():
        raise ValueError('Fixed-effect regression requires complete finite rows')
    residual = values.copy()
    for _ in range(200):
        previous = residual.to_numpy().copy()
        residual -= residual.groupby(frame.sgg_code).transform('mean')
        residual -= residual.groupby(frame.date).transform('mean')
        if np.max(np.abs(residual.to_numpy() - previous)) < 1e-9:
            break
    else:
        raise ValueError('Fixed-effect absorption did not converge')
    x = residual[features].to_numpy()
    if np.linalg.matrix_rank(x) < len(features):
        raise ValueError('Absorbed/collinear regressors; check common-date and invariant variables')
    groups = np.column_stack([pd.factorize(frame.sgg_code)[0], pd.factorize(frame.date)[0]])
    dof = len(frame) - len(features) - frame.sgg_code.nunique() - frame.date.nunique() + 1
    if dof <= 0:
        raise ValueError('Not enough residual degrees of freedom after fixed effects')
    fit = sm.OLS(residual[outcome].to_numpy(), x).fit(cov_type='cluster', cov_kwds={'groups': groups}, use_t=True)
    # Account for absorbed nuisance parameters in the finite-sample variance correction.
    correction = np.sqrt((len(frame) - len(features)) / dof)
    standard_error = fit.bse * correction
    from scipy.stats import t
    critical = t.ppf(.975, min(frame.sgg_code.nunique(), frame.date.nunique()) - 1)
    return pd.DataFrame({'feature': features, 'coefficient': fit.params, 'std_error': standard_error,
                         'ci_low': fit.params - critical * standard_error, 'ci_high': fit.params + critical * standard_error})


def event_design(frame, treated_codes, start_date, pre_months=6, post_months=12):
    """Single common-adoption cohort + never-treated controls; reference month -1.

    Staggered adoption needs a separate cohort-safe estimator; do not pool blindly.
    """
    frame = frame.copy()
    start = pd.Timestamp(start_date)
    date = pd.to_datetime(frame.date)
    months = (date.dt.year - start.year) * 12 + date.dt.month - start.month
    treated = frame.sgg_code.isin(treated_codes)
    names = []
    for lag in range(-pre_months, post_months + 1):
        if lag == -1:
            continue
        name = f'event_{"pre" if lag < 0 else "post"}_{abs(lag)}'
        frame[name] = (treated & months.eq(lag)).astype(float)
        names.append(name)
    frame = frame[months.between(-pre_months, post_months)].copy()
    return frame, names
