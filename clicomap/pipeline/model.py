"""Forecastable baseline and two-way fixed-effect diagnostic regression.

No policy coefficient is promoted to validated merely because OLS can be fitted.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm

from .common import DATA, WEATHER_COLUMNS, fingerprint, require_columns, validate_keys, write_frame, write_json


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
    def fit(self, frame):
        require_columns(frame, ['sgg_code', 'date', 'pm25', *WEATHER_COLUMNS])
        self.weather_columns = [col for col in WEATHER_COLUMNS if col != 'pblh_m' or frame[col].notna().all()]
        if frame.sgg_code.nunique() < 2 or len(frame) < 100:
            raise ValueError('Insufficient regions/observations')
        if not np.isfinite(frame[['pm25', *self.weather_columns]].to_numpy(float)).all():
            raise ValueError('Nonfinite training data')
        self.origin = str(pd.to_datetime(frame.date).min().date())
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
        x = (calendar_features(frame, self.origin, self.weather_columns) - self.center) / self.scale
        alpha = frame.sgg_code.map(self.intercepts)
        if alpha.isna().any() and not allow_unseen:
            raise ValueError('Unseen regions need explicit spatial-holdout mode')
        return alpha.fillna(self.global_intercept) + x.dot(self.coefficients)

    def artifact(self):
        return {'model_type': 'region_FE_calendar_weather_OLS', 'origin': self.origin,
                'weather_columns': self.weather_columns,
                'center': self.center.to_dict(), 'scale': self.scale.to_dict(),
                'coefficients': self.coefficients.to_dict(), 'intercepts': self.intercepts.to_dict(),
                'global_intercept': self.global_intercept,
                'policy_effect_validated': False, 'forecast_requires_weather': True}


def scores(y, predicted):
    error = np.asarray(y) - np.asarray(predicted)
    return {'rmse': float(np.sqrt(np.mean(error**2))), 'mae': float(np.mean(np.abs(error))),
            'bias': float(np.mean(-error)), 'n': len(error)}


def train_baseline(path, test_year=2025):
    if not path.exists():
        raise ValueError('No real joined panel. Run weather ingestion and panel first.')
    panel = pd.read_parquet(path)
    validate_keys(panel)
    require_columns(panel, ['training_eligible'])
    panel = panel[panel.training_eligible].sort_values(['date', 'sgg_code']).reset_index(drop=True)
    dates = pd.to_datetime(panel.date)
    train = panel[dates.dt.year < test_year].copy()
    test = panel[dates.dt.year == test_year].copy()
    if train.empty or test.empty or train.date.nunique() < 365:
        raise ValueError('Need >=1 year training and a nonempty held-out test year')
    model = ForecastBaseline().fit(train)
    test['prediction'] = model.predict(test, allow_unseen=True)
    test['unseen_region'] = ~test.sgg_code.isin(model.intercepts.index)
    seasonal = train.assign(month=train.date.dt.month).groupby(['sgg_code', 'month']).pm25.mean()
    test['seasonal_baseline'] = [seasonal.get((c, m), np.nan) for c, m in zip(test.sgg_code, test.date.dt.month)]
    comparable = test.dropna(subset=['seasonal_baseline'])
    if comparable.empty:
        raise ValueError('No comparable seasonal-baseline test records')
    report = {'data': fingerprint(path), 'train_end': str(train.date.max().date()), 'test_year': test_year,
              'temporal_test': scores(comparable.pm25, comparable.prediction),
              'seasonal_reference': scores(comparable.pm25, comparable.seasonal_baseline),
              'unseen_region_rows': int(test.unseen_region.sum()),
              'interpretation': 'Weather-conditioned hindcast, not an ex-ante weather forecast',
              'policy_effect_validated': False}
    # Geographic groups fixed without inspecting test outcomes.
    codes = sorted(train.sgg_code.unique())
    holdout = set(codes[::5])
    geo_train = train[~train.sgg_code.isin(holdout)].copy()
    geo_test = test[test.sgg_code.isin(holdout)].copy()
    if not geo_test.empty:
        geo_model = ForecastBaseline().fit(geo_train)
        report['spatial_temporal_holdout'] = scores(geo_test.pm25, geo_model.predict(geo_test, allow_unseen=True))
    report['beats_seasonal'] = report['temporal_test']['rmse'] < report['seasonal_reference']['rmse']
    directory = DATA / 'models' / 'baseline'
    write_json(directory / 'model.json', model.artifact())
    write_json(directory / 'validation.json', report)
    write_frame(directory / 'test_predictions.parquet', test)
    return report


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
