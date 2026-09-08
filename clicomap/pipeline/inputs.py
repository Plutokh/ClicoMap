"""Strict CSV inputs, panel assembly and local readiness report."""
from pathlib import Path
import numpy as np
import pandas as pd

from .common import (DATA, PROCESSED, WEATHER_COLUMNS, boundaries, fingerprint,
                     lineage, require_columns, validate_keys, write_frame, write_json)


def ingest_weather(files):
    frames = []
    valid_codes = set(boundaries().sgg_code)
    for path in files:
        raw = pd.read_csv(path, dtype={'sgg_code': str})
        require_columns(raw, ['sgg_code', 'date', 'timezone', 'hour_count', 'valid_hours', 'aggregation', *WEATHER_COLUMNS])
        if not raw.timezone.eq('Asia/Seoul').all():
            raise ValueError('Weather must be KST daily aggregates. UTC daily means cannot be relabeled.')
        raw['date'] = pd.to_datetime(raw.date, format='%Y-%m-%d')
        if not set(raw.sgg_code) <= valid_codes:
            raise ValueError('Weather contains codes absent from the fixed boundary')
        validate_keys(raw)
        for col in WEATHER_COLUMNS:
            raw[col] = pd.to_numeric(raw[col], errors='raise')
        limits = {'temperature_2m_c': (-90, 65), 'dewpoint_temperature_2m_c': (-100, 65),
                  'surface_pressure_hpa': (300, 1100), 'u10_ms': (-150, 150),
                  'v10_ms': (-150, 150), 'pblh_m': (0, 15000), 'precipitation_mm': (0, 2000)}
        good = raw.hour_count.eq(24) & raw.valid_hours.ge(24 - 1e-8)
        for col, (lo, hi) in limits.items():
            good &= raw[col].between(lo, hi)
        raw['quality_flag'] = np.where(good, 'reanalysis', 'invalid_or_incomplete_weather')
        raw.loc[~good, WEATHER_COLUMNS] = np.nan
        raw = lineage(raw, str(path), 'ECMWF/ERA5/HOURLY')
        raw['source_sha256'] = fingerprint(path)['sha256']
        frames.append(raw)
    if not frames:
        raise ValueError('No weather files supplied')
    out = pd.concat(frames, ignore_index=True)
    validate_keys(out)
    write_frame(PROCESSED / 'weather_sgg_daily.parquet', out)
    return f'Weather: {len(out):,} rows; {out.quality_flag.value_counts().to_dict()}'


def validate_policies(frame, codes):
    require_columns(frame, ['policy_id', 'policy_type', 'sgg_code', 'start_date', 'end_date',
                            'actual_output', 'unit', 'source_url', 'quality_flag'])
    frame = frame.copy()
    if frame.empty:
        raise ValueError('Policy registry is empty; supply actual records')
    validate_keys(frame, ('policy_id', 'sgg_code', 'start_date'))
    if not set(frame.sgg_code) <= set(codes):
        raise ValueError('Unknown policy region code')
    if not frame.policy_type.isin(['ev_transition', 'industrial_control']).all():
        raise ValueError('Only ev_transition and industrial_control are supported')
    for col in ['start_date', 'end_date']:
        frame[col] = pd.to_datetime(frame[col], format='%Y-%m-%d')
        if frame[col].isna().any():
            raise ValueError('Policy dates cannot be missing')
    if (frame.start_date > frame.end_date).any():
        raise ValueError('Policy end precedes start')
    frame['actual_output'] = pd.to_numeric(frame.actual_output, errors='raise')
    if (~np.isfinite(frame.actual_output) | (frame.actual_output < 0)).any():
        raise ValueError('Actual output must be finite and nonnegative')
    ev = frame.policy_type.eq('ev_transition')
    if not frame.loc[ev, 'unit'].eq('vehicles').all():
        raise ValueError('EV actual_output unit must be vehicles')
    if not frame.loc[~ev, 'unit'].isin(['tonnes_per_year', 'percent_reduction']).all():
        raise ValueError('Industrial output must be tonnes_per_year or percent_reduction')
    if (~ev).any():
        require_columns(frame, ['facility_id', 'pollutant'])
        if frame.loc[~ev, 'facility_id'].fillna('').astype(str).str.strip().eq('').any():
            raise ValueError('Industrial policies need facility identifiers')
        if not frame.loc[~ev, 'pollutant'].isin(['NOx', 'SOx', 'PM2.5', 'dust', 'VOC', 'NH3']).all():
            raise ValueError('Identify the industrial pollutant; stack dust is not PM2.5')
    if (frame.loc[frame.unit.eq('percent_reduction'), 'actual_output'] > 100).any():
        raise ValueError('Reduction percentage exceeds 100')
    if not frame.quality_flag.isin(['verified', 'estimated']).all():
        raise ValueError('quality_flag must be verified or estimated')
    verified = frame.quality_flag.eq('verified')
    if not frame.loc[verified, 'source_url'].fillna('').str.match(r'https?://[^\s]+\.[^\s]+').all():
        raise ValueError('Verified policies need evidence URLs')
    frame['training_eligible'] = verified & frame.actual_output.gt(0)
    return frame


def ingest_policies(path):
    out = validate_policies(pd.read_csv(path, dtype={'sgg_code': str}), boundaries().sgg_code)
    out = lineage(out, str(path), 'user-supplied policy evidence')
    out['source_sha256'] = fingerprint(path)['sha256']
    write_frame(PROCESSED / 'policy_registry.parquet', out)
    return f'{len(out)} policy records; eligibility still requires evidence review'


def build_panel():
    pm_path = PROCESSED / 'pm25_sgg_daily.parquet'
    weather_path = PROCESSED / 'weather_sgg_daily.parquet'
    if not pm_path.exists() or not weather_path.exists():
        raise ValueError('Build observed PM and ingest KST weather first')
    pm, weather = pd.read_parquet(pm_path), pd.read_parquet(weather_path)
    validate_keys(pm)
    validate_keys(weather)
    out = pm.merge(weather, on=['sgg_code', 'date'], how='left', suffixes=('_pm', '_weather'), validate='one_to_one')
    required_weather = [c for c in WEATHER_COLUMNS if c != 'pblh_m']
    complete_weather = out[required_weather].notna().all(axis=1)
    # PBLH may be omitted only for explicitly labeled ASOS records, not missing ERA5.
    complete_weather &= out.pblh_m.notna() | out.source_weather.eq('KMA ASOS')
    out['training_eligible'] = out.is_real.fillna(False) & complete_weather
    write_frame(PROCESSED / 'model_panel.parquet', out)
    return f'Panel: {len(out)} rows; eligible {out.training_eligible.sum()}'


def audit():
    report = {'boundary_count': len(boundaries()), 'datasets': {}, 'policy_effect_status': 'not_validated'}
    for name in ['pm25_sgg_daily', 'weather_sgg_daily', 'capss_sector_yearly', 'policy_registry', 'spatial_edges', 'model_panel']:
        path = PROCESSED / (name + '.parquet')
        entry = {'exists': path.exists()}
        if path.exists():
            frame = pd.read_parquet(path)
            entry['rows'] = len(frame)
            if 'quality_flag' in frame:
                entry['quality'] = {str(k): int(v) for k, v in frame.quality_flag.value_counts().items()}
            if 'date' in frame:
                entry['start'] = str(frame.date.min().date())
                entry['end'] = str(frame.date.max().date())
        report['datasets'][name] = entry
    report['next_required'] = [name for name in ['weather_sgg_daily', 'policy_registry']
                               if not report['datasets'][name]['exists']]
    write_json(PROCESSED / 'readiness.json', report)
    return report
