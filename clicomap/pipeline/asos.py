"""KMA ASOS CSV -> KST daily -> explicit distance-interpolated SGG weather."""
import numpy as np
import pandas as pd
from pyproj import Transformer

from .common import PROCESSED, boundaries, require_columns, validate_keys, write_frame, lineage, fingerprint


def normalize_asos(raw):
    require_columns(raw, ['지점', '일시', '기온(°C)', '습도(%)', '현지기압(hPa)', '풍속(m/s)', '풍향(16방위)', '강수량(mm)'])
    raw = raw.copy()
    raw['station_code'] = raw['지점'].astype(str)
    raw['timestamp'] = pd.to_datetime(raw['일시'])
    if raw.timestamp.dt.tz is not None or not raw.timestamp.eq(raw.timestamp.dt.floor('h')).all():
        raise ValueError('ASOS timestamps must be naive KST whole-hour values')
    validate_keys(raw, ('station_code', 'timestamp'))
    variables = {'기온(°C)': 'temperature_2m_c', '습도(%)': 'rh', '현지기압(hPa)': 'surface_pressure_hpa',
                 '풍속(m/s)': 'speed', '풍향(16방위)': 'direction', '강수량(mm)': 'precipitation_mm'}
    for original, column in variables.items():
        raw[column] = pd.to_numeric(raw[original], errors='coerce')
        raw.loc[raw[column].eq(-999), column] = np.nan
        prefix = original.split('(')[0]
        qc = prefix + ' QC플래그'
        if qc in raw:
            # Empty QC is not assumed to be an explicit error; bad/missing flags are excluded.
            raw.loc[pd.to_numeric(raw[qc], errors='coerce').isin([1, 9]), column] = np.nan
    raw.loc[~raw.rh.between(0.01, 100), 'rh'] = np.nan
    for col, bounds in {'temperature_2m_c': (-90, 65), 'surface_pressure_hpa': (300, 1100),
                        'speed': (0, 150), 'precipitation_mm': (0, 2000)}.items():
        raw.loc[~raw[col].between(*bounds), col] = np.nan
    # KMA label '16방위' uses degrees (0..360); do not multiply by 22.5.
    raw.loc[~raw.direction.between(0, 360), 'direction'] = np.nan
    angle = np.deg2rad(raw.direction)
    raw['u10_ms'] = -raw.speed * np.sin(angle)
    raw['v10_ms'] = -raw.speed * np.cos(angle)
    raw.loc[raw.speed.eq(0), ['u10_ms', 'v10_ms']] = 0.0
    a = np.log(raw.rh / 100) + 17.625 * raw.temperature_2m_c / (243.04 + raw.temperature_2m_c)
    raw['dewpoint_temperature_2m_c'] = 243.04 * a / (17.625 - a)
    raw['date'] = (raw.timestamp - pd.Timedelta(hours=1)).dt.normalize()
    cols = ['temperature_2m_c', 'dewpoint_temperature_2m_c', 'surface_pressure_hpa', 'u10_ms', 'v10_ms']
    group = raw.groupby(['station_code', 'date'])
    daily = group[cols].mean().where(group[cols].count() >= 18)
    # Blank precipitation is unknown; users should prefer official daily totals if hourly winter records are sparse.
    daily['precipitation_mm'] = group.precipitation_mm.sum(min_count=24)
    return daily.reset_index()


def read_kma_csv(path):
    try:
        return pd.read_csv(path, encoding='utf-8-sig', dtype={'지점': str})
    except UnicodeDecodeError:
        return pd.read_csv(path, encoding='cp949', dtype={'지점': str})


def normalize_daily_rain(raw):
    require_columns(raw, ['지점', '일시', '일강수량(mm)'])
    out = pd.DataFrame({'station_code': raw['지점'].astype(str),
                        'date': pd.to_datetime(raw['일시'], format='%Y-%m-%d'),
                        'daily_rain_mm': pd.to_numeric(raw['일강수량(mm)'], errors='coerce')})
    validate_keys(out, ('station_code', 'date'))
    out.loc[~out.daily_rain_mm.between(0, 2000), 'daily_rain_mm'] = np.nan
    return out


def ingest_asos(files, station_file, daily_rain=None):
    meta = pd.read_csv(station_file, dtype={'station_code': str})
    require_columns(meta, ['station_code', 'latitude', 'longitude'])
    validate_keys(meta, ('station_code',))
    if not meta.latitude.between(30, 40).all() or not meta.longitude.between(120, 135).all():
        raise ValueError('Invalid station coordinates')
    frames = []
    for path in files:
        frames.append(read_kma_csv(path))
    # Aggregate after concatenating to include the following day's 00 KST observation.
    daily = normalize_asos(pd.concat(frames, ignore_index=True))
    if not set(daily.station_code) <= set(meta.station_code):
        raise ValueError('Station metadata missing for some ASOS records')
    if daily_rain is not None:
        rain = normalize_daily_rain(read_kma_csv(daily_rain))
        daily = daily.merge(rain, on=['station_code', 'date'], how='left', validate='one_to_one')
        daily['precipitation_mm'] = daily.daily_rain_mm.combine_first(daily.precipitation_mm)
    write_frame(PROCESSED / 'asos_station_daily.parquet', daily)
    xy = Transformer.from_crs(4326, 5179, always_xy=True).transform(meta.longitude.to_numpy(), meta.latitude.to_numpy())
    center = boundaries().to_crs(5179).geometry.centroid
    geo = boundaries()
    rows = []
    cols = ['temperature_2m_c', 'dewpoint_temperature_2m_c', 'surface_pressure_hpa', 'u10_ms', 'v10_ms', 'precipitation_mm']
    for i, region in geo.iterrows():
        distances = np.hypot(xy[0] - center.iloc[i].x, xy[1] - center.iloc[i].y) / 1000
        indices = np.argsort(distances)[:3]
        indices = [j for j in indices if distances[j] <= 150]
        if not indices:
            continue  # joined PM panel will retain the missing weather rows
        weights = {meta.station_code.iloc[j]: 1 / max(distances[j], 1)**2 for j in indices}
        sub = daily[daily.station_code.isin(weights)].copy()
        for day, records in sub.groupby('date'):
            row = {'sgg_code': region.sgg_code, 'date': day, 'nearest_station_km': float(distances[indices[0]])}
            for col in cols:
                valid = records[col].notna()
                row[col] = float(np.average(records.loc[valid, col], weights=records.loc[valid, 'station_code'].map(weights))) if valid.any() else np.nan
            row['pblh_m'] = np.nan
            rows.append(row)
    out = pd.DataFrame(rows)
    if out.empty:
        raise ValueError('No ASOS stations within 150 km')
    out['quality_flag'] = np.where(out[cols].notna().all(axis=1), 'asos_idw', 'incomplete_asos')
    out['timezone'] = 'Asia/Seoul'
    sources = [*files, station_file] + ([daily_rain] if daily_rain is not None else [])
    out = lineage(out, ';'.join(map(str, sources)), 'KMA ASOS')
    out['source_sha256'] = ';'.join(fingerprint(p)['sha256'] for p in sources)
    out['is_interpolated'] = True
    out['aggregation'] = 'station_idw_3_within_150km'
    validate_keys(out)
    write_frame(PROCESSED / 'weather_sgg_daily.parquet', out)
    return f'{len(out)} ASOS-derived region-days; PBLH unavailable'
