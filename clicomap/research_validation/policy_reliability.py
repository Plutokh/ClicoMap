"""Time-separated background forecasts and retrospective weather diagnostics.

No policy-response coefficient is estimated here. Event residuals include all
unmeasured causes; neighboring observations are not untreated controls.
"""
from dataclasses import dataclass
import numpy as np
import pandas as pd

from .normal_context import WEATHER, features
from clicomap.data_access.policy_history import quality_checked_observations

VERSION = 'policy_reliability_research_v1'


def checked_panel(observed, weather):
    """One region/day, quality-filtered targets and weather, never zero-fill gaps."""
    frames = []
    for label, frame in [('observed', observed), ('weather', weather)]:
        frame = frame.copy(deep=True)
        frame['date'] = pd.to_datetime(frame.date)
        frame['sgg_code'] = frame.sgg_code.astype(str).str.zfill(5)
        if frame.date.isna().any() or frame.duplicated(['sgg_code', 'date']).any():
            raise ValueError(f'{label}: duplicate or invalid region/day')
        if 'timezone' in frame and not frame.timezone.eq('Asia/Seoul').all():
            raise ValueError(f'{label}: KST daily records required')
        frames.append(frame)
    observed, weather = frames
    observed = quality_checked_observations(observed)
    observed['pm25'] = pd.to_numeric(observed.pm25, errors='coerce').where(lambda v: np.isfinite(v) & v.ge(0))
    valid = weather.quality_flag.eq('reanalysis') & ~weather.is_interpolated & weather.valid_hours.eq(24)
    fields = [c for c in (*WEATHER, 'u10_ms', 'v10_ms', 'dewpoint_temperature_2m_c') if c in weather]
    for field in fields:
        weather[field] = pd.to_numeric(weather[field], errors='coerce').replace([np.inf, -np.inf], np.nan)
        if field in ('pblh_m', 'precipitation_mm', 'wind_speed_mean_ms'):
            weather.loc[weather[field].lt(0), field] = np.nan
    weather.loc[~valid, fields] = np.nan
    result = observed[['sgg_code', 'date', 'pm25']].merge(weather[['sgg_code', 'date', *fields]],
        on=['sgg_code', 'date'], how='left', validate='one_to_one', indicator=True)
    quality = dict(observed_rows=len(observed), weather_rows=len(weather),
        valid_pm_days=int(observed.pm25.notna().sum()), weather_qualified_rows=int(valid.sum()),
        weather_unmatched_rows=int(result._merge.ne('both').sum()),
        region_count=int(observed.sgg_code.nunique()), duplicate_keys=0)
    return result.drop(columns='_merge'), quality


@dataclass
class Ridge:
    columns: list
    median: pd.Series
    mean: np.ndarray
    scale: np.ndarray
    coefficient: np.ndarray

    @classmethod
    def fit(cls, x, y, alpha):
        median = x.median().fillna(0.)
        values = x.fillna(median).to_numpy(dtype=float)
        mean, scale = values.mean(axis=0), values.std(axis=0)
        scale[scale < 1e-10] = 1.
        z = np.column_stack([np.ones(len(values)), (values - mean) / scale])
        penalty = np.eye(z.shape[1]) * alpha
        penalty[0, 0] = 0.
        coefficient = np.linalg.solve(z.T @ z + penalty, z.T @ np.asarray(y))
        return cls(list(x), median, mean, scale, coefficient)

    def contributions(self, x):
        values = x[self.columns].fillna(self.median).to_numpy(dtype=float)
        return pd.DataFrame((values - self.mean) / self.scale * self.coefficient[1:], index=x.index, columns=self.columns)

    def predict(self, x):
        return self.coefficient[0] + self.contributions(x).sum(axis=1).to_numpy()


def metrics(y, predicted, lower=None, upper=None):
    y, predicted = np.asarray(y), np.asarray(predicted)
    good = np.isfinite(y) & np.isfinite(predicted)
    if not good.any():
        return dict(n=0, mae=None, rmse=None, bias=None, coverage=None, mean_width=None)
    error = predicted[good] - y[good]
    return dict(n=int(good.sum()), mae=float(np.abs(error).mean()), rmse=float(np.sqrt((error**2).mean())),
        bias=float(error.mean()), coverage=float(((y[good] >= np.asarray(lower)[good]) & (y[good] <= np.asarray(upper)[good])).mean()) if lower is not None else None,
        mean_width=float((np.asarray(upper)[good] - np.asarray(lower)[good]).mean()) if lower is not None else None)


def interval_radius(residuals, coverage=.9):
    values = np.sort(np.abs(np.asarray(residuals)))
    values = values[np.isfinite(values)]
    if len(values) < 60 or not 0 < coverage < 1:
        raise ValueError('At least 60 calibration dates and valid coverage required')
    rank = min(len(values), int(np.ceil((len(values) + 1) * coverage)))
    return float(values[rank - 1])


def _select(train_x, train_y, validation_x, validation_y):
    trials = []
    for alpha in (.1, 1., 10., 100.):
        model = Ridge.fit(train_x, train_y, alpha)
        trials.append(dict(alpha=alpha, mae=metrics(validation_y, model.predict(validation_x))['mae']))
    return min(trials, key=lambda t: (t['mae'], t['alpha']))['alpha'], trials


def background_forecast(region_panel, test_year=2025):
    """Fit -> choose (H1) -> refit -> calibrate (H2) -> frozen next-year test.

    Every observed/weather feature precedes the target day. Reanalysis availability
    at the historical issue time remains unverified: this is a hindcast only.
    """
    daily = region_panel[['date', 'pm25']]
    target, base = features(daily, region_panel[['date', *WEATHER]])
    augmented = base.copy()
    augmented['pm_lag_3'] = target.pm25.shift(3)
    augmented['pm_prior_ewm_7'] = target.pm25.shift(1).ewm(span=7, min_periods=7).mean()
    met = region_panel.set_index('date').reindex(base.index)
    for field in ('u10_ms', 'v10_ms', 'dewpoint_temperature_2m_c'):
        if field in met:
            augmented[field + '_lag_1'] = met[field].shift(1)
    for field in ('pblh_m', 'precipitation_mm'):
        augmented['log_' + field + '_lag_1'] = np.log1p(base[field + '_lag_1'])
    eligible = target.pm25.notna() & base.pm_lag_1.notna()
    year = base.index.year
    fit = eligible & (year <= test_year - 2)
    select = eligible & (year == test_year - 1) & (base.index.month <= 6)
    calibration = eligible & (year == test_year - 1) & (base.index.month >= 7)
    test = eligible & (year == test_year)
    if min(fit.sum(), select.sum(), calibration.sum(), test.sum()) < 90:
        raise ValueError('Insufficient chronological train/select/calibration/test records')
    candidates = {'ridge_original_features': base, 'ridge_augmented': augmented}
    trials = []
    for name, x in candidates.items():
        alpha, attempts = _select(x.loc[fit], target.pm25.loc[fit], x.loc[select], target.pm25.loc[select])
        trials.append(dict(model=name, alpha=alpha, mae=min(t['mae'] for t in attempts)))
    trials.append(dict(model='persistence', alpha=None, mae=metrics(target.pm25.loc[select], base.pm_lag_1.loc[select])['mae']))
    selected = min(trials, key=lambda t: (t['mae'], t['model']))
    predicted = {}
    radii = {}
    for name, x in candidates.items():
        alpha = next(t['alpha'] for t in trials if t['model'] == name)
        model = Ridge.fit(x.loc[fit | select], target.pm25.loc[fit | select], alpha)
        # Clip point predictions consistently in calibration and test.
        predicted[name] = np.maximum(0., model.predict(x.loc[test]))
        radii[name] = interval_radius(target.pm25.loc[calibration] - np.maximum(0., model.predict(x.loc[calibration])))
    predicted['persistence'] = base.pm_lag_1.loc[test].to_numpy()
    radii['persistence'] = interval_radius(target.pm25.loc[calibration] - base.pm_lag_1.loc[calibration])
    out = pd.DataFrame(dict(date=base.index[test], observed=target.pm25.loc[test].to_numpy()))
    cutoff = float(target.pm25.loc[fit].quantile(.8))
    groups = {'all': np.ones(len(out), dtype=bool), 'high_training_p80': out.observed.gt(cutoff).to_numpy()}
    for name, months in [('winter', [12, 1, 2]), ('spring', [3, 4, 5]), ('summer', [6, 7, 8]), ('autumn', [9, 10, 11])]:
        groups[name] = out.date.dt.month.isin(months).to_numpy()
    rows = []
    for name in (*candidates, 'persistence', 'selected_pretest'):
        actual_name = selected['model'] if name == 'selected_pretest' else name
        p, q = predicted[actual_name], radii[actual_name]
        low, high = np.maximum(0., p - q), p + q
        for group, mask in groups.items():
            rows.append(dict(model=name, selected_model=actual_name, group=group,
                **metrics(out.observed[mask], p[mask], low[mask], high[mask])))
        if name in ('persistence', 'selected_pretest'):
            out[name], out[name + '_lower'], out[name + '_upper'] = p, low, high
    return dict(version=VERSION, test_year=test_year, selection=selected, trials=trials,
        fit_days=int(fit.sum()), selection_days=int(select.sum()), calibration_days=int(calibration.sum()),
        test_days=int(test.sum()), calibration_target_coverage=.9,
        interval_guarantee=False, production_enabled=False, input_availability_verified=False), pd.DataFrame(rows), out


def weather_attribution(region_panel, test_year):
    """Additive conditional association; signed weather terms sum to model output.

    Baseline is training weather mean with the same calendar. Residuals must never
    be relabeled policy effect, domestic emissions, or foreign-source contribution.
    """
    frame = region_panel.set_index('date').sort_index()
    x = frame[list(WEATHER)].copy()
    x['pblh_m'] = np.log1p(x.pblh_m)
    x['precipitation_mm'] = np.log1p(x.precipitation_mm)
    phase = 2 * np.pi * (x.index.dayofyear - 1) / 365.25
    for harmonic in (1, 2):
        x[f'season_sin_{harmonic}'] = np.sin(phase * harmonic)
        x[f'season_cos_{harmonic}'] = np.cos(phase * harmonic)
    x['weekend'] = (x.index.dayofweek >= 5).astype(float)
    x['trend_year'] = (x.index - pd.Timestamp('2018-01-01')).days / 365.25
    # Current weather is deliberately restricted to retrospective explanation.
    good = frame.pm25.notna() & frame[list(WEATHER)].notna().all(axis=1)
    fit = good & (x.index.year <= test_year - 2)
    validation = good & (x.index.year == test_year - 1)
    test = good & (x.index.year == test_year)
    if fit.sum() < 365 or validation.sum() < 90 or test.sum() < 90:
        raise ValueError('Insufficient weather attribution history')
    alpha, _ = _select(x.loc[fit], frame.pm25.loc[fit], x.loc[validation], frame.pm25.loc[validation])
    model = Ridge.fit(x.loc[fit | validation], frame.pm25.loc[fit | validation], alpha)
    contributions = model.contributions(x.loc[test])
    result = pd.DataFrame(dict(date=x.index[test], observed=frame.pm25.loc[test],
        weather_model=model.predict(x.loc[test])))
    for field in WEATHER:
        result[field + '_contribution'] = contributions[field]
    result['weather_sum'] = contributions[list(WEATHER)].sum(axis=1)
    result['same_calendar_mean_weather'] = result.weather_model - result.weather_sum
    result['unexplained_residual'] = result.observed - result.weather_model
    training_weather = x.loc[fit | validation, list(WEATHER)]
    result['weather_outside_training_range'] = ((x.loc[test, list(WEATHER)] < training_weather.min()) |
        (x.loc[test, list(WEATHER)] > training_weather.max())).any(axis=1)
    result['negative_weather_prediction'] = result.weather_model.lt(0)
    base_mae = metrics(result.observed, result.weather_model)['mae']
    importance = []
    rng = np.random.default_rng(42)
    # Permute within month to reduce seasonal mixing; correlated features still matter.
    for field in WEATHER:
        errors = []
        for _ in range(20):
            values = x.loc[test, field].to_numpy()
            permuted = values.copy()
            months = x.index[test].month.to_numpy()
            for month in range(1, 13):
                idx = np.flatnonzero(months == month)
                permuted[idx] = rng.permutation(values[idx])
            position = model.columns.index(field)
            shifted = result.weather_model.to_numpy() + (permuted - values) / model.scale[position] * model.coefficient[position + 1]
            errors.append(float(np.abs(shifted - result.observed.to_numpy()).mean()) - base_mae)
        importance.append(dict(factor=field, mean_absolute_contribution_ug_m3=float(contributions[field].abs().mean()),
            permutation_mae_increase=float(np.mean(errors)), permutation_sd=float(np.std(errors))))
    return dict(test_year=test_year, alpha=alpha, **metrics(result.observed, result.weather_model),
        interpretation='conditional_weather_association_not_causal_source_apportionment'), pd.DataFrame(importance), result.reset_index(drop=True)


def event_changes(daily, events, region):
    """Complete ±3-day windows; preserve missing and overlapping event flags."""
    frame = daily.set_index('date')
    rows = []
    for event in events:
        when = pd.Timestamp(event['date'])
        before = frame.reindex(pd.date_range(when - pd.Timedelta(days=3), when - pd.Timedelta(days=1)))
        after = frame.reindex(pd.date_range(when + pd.Timedelta(days=1), when + pd.Timedelta(days=3)))
        record = dict(event_id=event['id'], date=event['date'], region=region,
            listed_in_scope=str(region)[:2] in event['sido_prefixes'],
            policy_effect_ug_m3=None, interpretation='observed_and_weather_associated_change_only',
            overlaps_other_listed_event=any(e['id'] != event['id'] and abs((pd.Timestamp(e['date']) - when).days) <= 3 for e in events))
        for field in ('observed', 'weather_sum', 'same_calendar_mean_weather', 'unexplained_residual'):
            good = field in before and before[field].notna().all() and after[field].notna().all()
            record[field + '_after_minus_before'] = float(after[field].mean() - before[field].mean()) if good else None
        rows.append(record)
    return rows
