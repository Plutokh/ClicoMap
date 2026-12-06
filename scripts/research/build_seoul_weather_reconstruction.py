"""Freeze an observation reconstruction for the Seoul 2-part vehicle case.

Use 2019–2023 winter months (Dec and Jan–Mar) to fit. Evaluate the fixed
specification on the 2018 incident and each subsequent 2024/2025 winter. The
city-wide ERA5 signal sets the daily level. A separate shrinkage regression
uses yesterday's local deviation and district offsets for spatial detail.
"""

import json
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from clicomap.data_access.paired_daily_pm25 import (
    ROTATION_CASE_ID, ROTATION_DATES, ROTATION_ISSUED, load_rotation_case,
)
from clicomap.data_access.paths import DataPaths, REPOSITORY


WEATHER = ['temperature_2m_c', 'dewpoint_temperature_2m_c', 'wind_speed_mean_ms',
           'u10_ms', 'v10_ms', 'pblh_m', 'precipitation_mm']
CITY_FEATURES = ['lag', 'temperature_2m_c', 'relative_humidity_pct', 'wind_speed_mean_ms',
                 'u10_ms', 'v10_ms', 'log_pblh', 'log_rain']
NORMAL_KEYS = ['lag_only', 'weather']


def ridge():
    return make_pipeline(StandardScaler(), Ridge(alpha=10))


def evidence_rows(paths, case):
    geometry = json.loads(paths.boundary.read_text(encoding='utf-8'))
    names = {p['sgg_code']: p['sgg_short_name'] for feature in geometry['features']
             if (p := feature['properties'])['sgg_code'].startswith('11')}
    if set(names.values()) != case['districts'].keys():
        raise ValueError('Seoul district crosswalk differs from the archived simulations')
    cohort = [code for code, name in names.items()
              if all(row['observed'] is not None for row in case['districts'][name]['rows'])]
    if len(cohort) != 24:
        raise ValueError('Unexpected archived comparison cohort')
    pm_path = paths.processed / 'pm25_sgg_daily.parquet'
    wx_path = paths.processed / 'weather_sgg_daily.parquet'
    columns = ['sgg_code', 'date', 'valid_hours', 'quality_flag', 'is_interpolated']
    filters = [('sgg_code', 'in', cohort)]
    pm = pd.read_parquet(pm_path, columns=[*columns, 'is_real', 'pm25'], filters=filters)
    wx = pd.read_parquet(wx_path, columns=[*columns, *WEATHER], filters=filters)
    pm = pm[pm['is_real'] & pm['quality_flag'].eq('observed') & ~pm['is_interpolated']
            & pm['valid_hours'].ge(case['minimum_observed_hours'])]
    wx = wx[wx['quality_flag'].eq('reanalysis') & ~wx['is_interpolated'] & wx['valid_hours'].eq(24)]
    if any(frame.duplicated(['date', 'sgg_code']).any() for frame in (pm, wx)):
        raise ValueError('Non-unique district and date rows')
    for frame in (pm, wx):
        frame['date'] = pd.to_datetime(frame['date'])
    wx = wx.dropna(subset=WEATHER).copy()
    temp, dew = wx['temperature_2m_c'], wx['dewpoint_temperature_2m_c']
    wx['relative_humidity_pct'] = (100 * np.exp(17.625 * dew / (243.04 + dew)
                                              - 17.625 * temp / (243.04 + temp))).clip(0, 100)
    observed = pm.pivot(index='date', columns='sgg_code', values='pm25').dropna().asfreq('D')
    lag = observed.shift(1)
    raw_city_weather = wx.groupby('date')
    city_weather = raw_city_weather[[*WEATHER, 'relative_humidity_pct']].mean()
    city_weather = city_weather.loc[raw_city_weather.size().eq(len(cohort))]
    city = city_weather.assign(lag=lag.mean(axis=1), observed=observed.mean(axis=1))
    city['log_pblh'] = np.log1p(city['pblh_m'])
    city['log_rain'] = np.log1p(city['precipitation_mm'])
    return city, lag, observed, names, cohort, (pm_path, wx_path)


def fit_and_predict(city, lag, observed):
    date_index = city.index
    train = (date_index.year.isin(range(2019, 2024)) & date_index.month.isin([1, 2, 3, 12])
             & city[[*CITY_FEATURES, 'observed']].notna().all(axis=1))
    usable = city[[*CITY_FEATURES]].notna().all(axis=1)
    predictions = city.loc[usable, ['observed']].copy()
    for key, columns in zip(NORMAL_KEYS, (['lag'], CITY_FEATURES), strict=True):
        model = ridge().fit(city.loc[train, columns], city.loc[train, 'observed'])
        predictions[key] = model.predict(city.loc[usable, columns])

    # Distinguish a background weather signal from within-city spatial variation.
    previous = lag.loc[predictions.index].rename_axis(columns='district').stack().rename('lag_local').reset_index()
    targets = observed.rename_axis(columns='district').stack().rename('observed_local').reset_index()
    district = previous.merge(targets, how='left', on=['date', 'district'], validate='one_to_one')
    district = district.join(city[['lag', 'observed']], on='date')
    district['lag_deviation'] = district['lag_local'] - district['lag']
    spatial_features = pd.concat([district[['lag_deviation']], pd.get_dummies(district['district'], dtype=float)], axis=1)
    spatial_train = district['date'].isin(city.index[train])
    residual = district['observed_local'] - district['observed']
    spatial = ridge().fit(spatial_features.loc[spatial_train], residual.loc[spatial_train])
    district['local_deviation'] = spatial.predict(spatial_features)
    district = district.join(predictions[NORMAL_KEYS], on='date')
    district[NORMAL_KEYS] = district[NORMAL_KEYS].add(district['local_deviation'], axis=0).clip(lower=0)
    return int(train.sum()), predictions, district


def scores(district):
    actual = district['observed_local']
    return {'days': district['date'].nunique(), 'district_days': len(district),
            **{key: round(float((district[key] - actual).abs().mean()), 6) for key in NORMAL_KEYS}}


def build(paths, comparison_path):
    case = load_rotation_case(paths)
    city, lag, observed, names, cohort, source_files = evidence_rows(paths, case)
    train_days, predictions, district = fit_and_predict(city, lag, observed)
    later = district[district['date'].dt.year.isin([2024, 2025])
                     & district['date'].dt.month.isin([1, 2, 3, 12])].dropna(subset=['observed_local'])
    later_scores = {str(year): scores(later[later['date'].dt.year.eq(year)]) for year in [2024, 2025]}
    later_scores['overall'] = scores(later)
    later_scores['high'] = scores(later[later['observed_local'].gt(35)])
    if any(not entry['weather'] < entry['lag_only'] for entry in later_scores.values()):
        raise ValueError(f'Weather did not improve all independent-period benchmarks: {later_scores}')

    incident = []
    for date in ROTATION_DATES:
        day = pd.Timestamp(date)
        today = district.loc[district['date'].eq(day)].set_index('district')
        if set(today.index) != set(cohort):
            raise ValueError(f'Incomplete incident data: {date}')
        signals = {label: round(float(city.at[day, key]), 6) for label, key in (
            ('wind_ms', 'wind_speed_mean_ms'), ('humidity_pct', 'relative_humidity_pct'),
            ('mixing_height_m', 'pblh_m'), ('temperature_c', 'temperature_2m_c'), ('rain_mm', 'precipitation_mm'),
        )}
        # Use the fixed policy comparison's actual observations for the incident metrics.
        values = {names[code]: {key: round(float(row[key]), 6) for key in NORMAL_KEYS}
                  for code, row in today.iterrows()}
        incident.append({'date': date, 'signals': signals, 'districts': values,
                         'weather_shift': round(float(predictions.at[day, 'weather'] - predictions.at[day, 'lag_only']), 6)})
    incident_errors = []
    for record in incident:
        day = record['date']
        for name, values in record['districts'].items():
            actual = next(row['observed'] for row in case['districts'][name]['rows'] if row['date'] == day)
            incident_errors.append({'date': day, 'observed_local': actual, **values})
    incident_errors = pd.DataFrame(incident_errors)
    return {
        'schema': 1, 'case_id': ROTATION_CASE_ID,
        'comparison_sha256': sha256(comparison_path.read_bytes()).hexdigest(),
        'input_sha256': {path.name: sha256(path.read_bytes()).hexdigest() for path in source_files},
        'training': {'start_year': 2019, 'end_year': 2023, 'months': [1, 2, 3, 12], 'days': train_days},
        'holdout': later_scores,
        'incident': {key: scores(rows) for key, rows in (
            ('all', incident_errors), ('issued', incident_errors[incident_errors['date'].isin(ROTATION_ISSUED)]),
        )},
        'rows': incident,
    }


if __name__ == '__main__':
    directory = REPOSITORY / 'data/paired_daily_pm25' / ROTATION_CASE_ID
    result = build(DataPaths.from_environment(), directory / 'comparison.json')
    (directory / 'weather-reconstruction.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8', newline='\n')
    print(json.dumps({'holdout': result['holdout'], 'incident': result['incident']}, indent=2))
