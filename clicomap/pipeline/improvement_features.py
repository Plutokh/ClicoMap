"""Auditable hindcast features. PM predictors are strictly earlier calendar days.

Current-day ERA5 is retrospective, NOT forecast-issue-time information. Historical
AirKorea finalized observations also do not establish real-time availability.
"""
from pathlib import Path
import io
import json
import zipfile

import numpy as np
import pandas as pd

from .common import (DATA, PROCESSED, WEATHER_COLUMNS, RegionMapper, boundaries,
                     daily_dates, fingerprint, validate_keys, write_frame, write_json)
from .observations import normalize_pm

RAW_NEW = DATA / 'raw/model_improvement_2026-09-12'
IMPROVED = PROCESSED / 'model_improvement'


def geometry_table():
    geo = boundaries()
    centers = geo.to_crs(5179).centroid.to_crs(4326)
    return pd.DataFrame({'sgg_code': geo.sgg_code, 'latitude': centers.y,
                         'longitude': centers.x}).reset_index(drop=True)


def exact_lag(frame, columns, days):
    if days < 1:
        raise ValueError('Only strictly past lags are permitted')
    validate_keys(frame)
    shifted = frame.set_index(['sgg_code', 'date'])[columns].copy()
    shifted.index = pd.MultiIndex.from_arrays([
        shifted.index.get_level_values(0), shifted.index.get_level_values(1) + pd.Timedelta(days=days)],
        names=['sgg_code', 'date'])
    return shifted.reindex(pd.MultiIndex.from_frame(frame[['sgg_code', 'date']])).set_axis(frame.index)


def build_features(panel, geometry=None):
    panel = panel.copy().sort_values(['date', 'sgg_code']).reset_index(drop=True)
    validate_keys(panel)
    panel['date'] = daily_dates(panel.date)
    if 'pm_eligible' in panel:
        panel.loc[~panel.pm_eligible, 'pm25'] = np.nan
    geo = geometry_table() if geometry is None else geometry
    if geo.sgg_code.duplicated().any() or not set(panel.sgg_code) <= set(geo.sgg_code):
        raise ValueError('Missing or ambiguous district geometry')
    geo = geo.sort_values('sgg_code').reset_index(drop=True)
    x = panel[['sgg_code', 'date', 'pm25', 'training_eligible', *WEATHER_COLUMNS]].copy()
    for col in ['wind_speed_mean_ms']:
        if col in panel:
            x[col] = panel[col]
    for col in ['latitude', 'longitude']:
        x[col] = panel.sgg_code.map(geo.set_index('sgg_code')[col])
    x['region_id'] = panel.sgg_code.map(dict(zip(geo.sgg_code, range(len(geo)))))
    x['province_id'] = panel.sgg_code.str[:2].astype(int)
    x['year'] = panel.date.dt.year
    x['month'] = panel.date.dt.month
    x['weekday'] = panel.date.dt.dayofweek
    doy = panel.date.dt.dayofyear
    x['doy_sin'] = np.sin(2 * np.pi * doy / 365.25)
    x['doy_cos'] = np.cos(2 * np.pi * doy / 365.25)
    x['wind_vector_speed_ms'] = np.hypot(x.u10_ms, x.v10_ms)
    x['ventilation_proxy_m2s'] = x.wind_vector_speed_ms * x.pblh_m
    # RH from daily mean T/Td is an approximation, not daily mean measured RH.
    t, td = x.temperature_2m_c, x.dewpoint_temperature_2m_c
    x['rh_from_daily_means_pct'] = 100 * np.exp(17.625 * td / (243.04 + td) - 17.625 * t / (243.04 + t))
    lagged_weather = exact_lag(panel, WEATHER_COLUMNS, 1)
    for col in WEATHER_COLUMNS:
        x['previous_' + col] = lagged_weather[col]
        x['change_' + col] = x[col] - lagged_weather[col]
    for days in (1, 2, 3, 7):
        x[f'pm_lag{days}'] = exact_lag(panel, ['pm25'], days).pm25
    past_week = pd.concat([exact_lag(panel, ['pm25'], k).pm25 for k in range(1, 8)], axis=1)
    x['pm_past7_mean'] = past_week.mean(axis=1)
    x['pm_past7_count'] = past_week.count(axis=1)
    x['pm_past7_max'] = past_week.max(axis=1)
    national = panel.groupby('date').pm25.mean()
    national.index += pd.Timedelta(days=1)
    x['pm_national_lag1'] = panel.date.map(national)
    # Receptor wind direction with source->receptor displacement. No contemporaneous PM.
    lat, lon = geo.latitude.to_numpy(), geo.longitude.to_numpy()
    north = (lat[:, None] - lat[None, :]) * 111.2
    east = (lon[:, None] - lon[None, :]) * 111.2 * np.cos(np.deg2rad((lat[:, None] + lat[None, :]) / 2))
    distance = np.hypot(north, east)
    base = np.exp(-distance / 150) * (distance <= 500) * (distance > 0)
    for _, rows in x.groupby('date', sort=False):
        positions = pd.Index(geo.sgg_code).get_indexer(rows.sgg_code)
        lag = pd.Series(rows.pm_lag1.to_numpy(), index=rows.sgg_code).reindex(geo.sgg_code).to_numpy()
        valid = np.isfinite(lag)
        u, v = rows.u10_ms.to_numpy(), rows.v10_ms.to_numpy()
        speed = np.hypot(u, v)
        projection = (u[:, None] * east[positions] + v[:, None] * north[positions])
        denom = np.maximum(speed[:, None] * distance[positions], 1e-9)
        direction = np.maximum(projection / denom, 0) ** 2
        direction[speed < .5] = 1  # documented calm-wind distance fallback
        for name, weight in [('pm_neighbor_lag1', base[positions]),
                             ('pm_upwind_lag1', base[positions] * direction)]:
            total = weight @ valid.astype(float)
            value = (weight @ np.nan_to_num(lag)) / np.where(total > 0, total, np.nan)
            x.loc[rows.index, name] = value
    return x


def normalize_fresh_observations(archive=RAW_NEW / 'airkorea_2026.zip'):
    """Separate fresh-test dataset; never overwrites the historical canonical panel."""
    archive = Path(archive)
    crosswalk = pd.read_parquet(PROCESSED / 'station_boundary_crosswalk.parquet')
    mapper = RegionMapper(station_crosswalk=crosswalk)
    parts, reports = [], []
    with zipfile.ZipFile(archive) as z:
        for member in z.namelist():
            if not member.endswith('.xlsx'):
                continue
            raw = pd.read_excel(io.BytesIO(z.read(member)), engine='calamine')
            daily, unmatched, _ = normalize_pm(raw, mapper)
            parts.append(daily)
            reports.append({'member': member, 'raw_rows': len(raw),
                            'unmatched_locations': unmatched.to_dict('records')})
    out = pd.concat(parts, ignore_index=True)
    validate_keys(out)
    if not out.date.dt.year.eq(2026).all():
        raise ValueError('Fresh archive contains another year')
    write_frame(IMPROVED / 'pm25_fresh_2026.parquet', out)
    write_json(IMPROVED / 'pm25_fresh_2026_quality.json', {
        'source': fingerprint(archive), 'members': reports,
        'source_status': 'AirKorea 2026 provisional, subject to annual revision',
        'rows': len(out), 'observed': int(out.pm25.notna().sum()),
        'start': str(out.date.min().date()), 'end': str(out.date.max().date()),
        'normalization': 'urban stations; >=18 valid hours per station-day; unweighted station mean',
        'statistics_not_printed_before_model_freeze': True})
    return out


def fresh_panel():
    pm_path = IMPROVED / 'pm25_fresh_2026.parquet'
    pm = pd.read_parquet(pm_path) if pm_path.exists() else normalize_fresh_observations()
    files = list((PROCESSED / 'era5_validation_2026').glob('era5_sgg_daily_kst_2026-01_2026-02.csv'))
    if len(files) != 1:
        raise ValueError('Fresh ERA5 collection/conversion is not complete')
    weather = pd.read_csv(files[0], dtype={'sgg_code': str}, parse_dates=['date'])
    validate_keys(weather)
    if not weather.timezone.eq('Asia/Seoul').all() or not weather.hour_count.eq(24).all() or not np.isclose(weather.valid_hours, 24).all():
        raise ValueError('Fresh weather has invalid KST/24-hour coverage')
    if not np.isfinite(weather[WEATHER_COLUMNS]).all().all():
        raise ValueError('Missing fresh weather')
    out = weather.merge(pm[['sgg_code', 'date', 'pm25', 'is_real']], on=['sgg_code', 'date'], how='left', validate='one_to_one')
    out['pm_eligible'] = out.pm25.notna() & out.pm25.ge(0) & out.is_real.eq(True)
    out['training_eligible'] = out.pm_eligible
    write_frame(IMPROVED / 'fresh_panel_2026.parquet', out)
    return out
