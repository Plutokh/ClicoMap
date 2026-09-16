"""CDS ERA5 archives -> fixed-boundary, strict KST hour-ending daily CSVs.

Run from the repository root: python -m clicomap.pipeline.era5_cds --help
Native 0.25-degree cells are intersected with polygons in equal-area EPSG:6933.
This is spatial aggregation of reanalysis, NOT meteorological downscaling.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
from netCDF4 import Dataset, num2date
from scipy.sparse import csr_matrix
from shapely.geometry import box

from .common import (DATA, PROCESSED, WEATHER_COLUMNS, boundaries, fingerprint,
                     validate_keys, write_json)

SOURCE = 'CDS/reanalysis-era5-single-levels'
RAW = DATA / 'raw/weather/cds'
OUTPUT = PROCESSED / 'era5_daily_csv'
VARIABLES = {
    't2m': ('temperature_2m_c', 'K', 1., -273.15, (-90., 65.)),
    'd2m': ('dewpoint_temperature_2m_c', 'K', 1., -273.15, (-100., 65.)),
    'sp': ('surface_pressure_hpa', 'Pa', .01, 0., (300., 1100.)),
    'u10': ('u10_ms', 'm s**-1', 1., 0., (-150., 150.)),
    'v10': ('v10_ms', 'm s**-1', 1., 0., (-150., 150.)),
    'blh': ('pblh_m', 'm', 1., 0., (0., 15000.)),
    'tp': ('precipitation_mm', 'm', 1000., 0., (0., 2000.)),
}


@dataclass
class Hourly:
    times: pd.DatetimeIndex
    lat: np.ndarray
    lon: np.ndarray
    values: dict[str, np.ndarray]


def month_periods(start, end):
    start, end = pd.Period(start, freq='M'), pd.Period(end, freq='M')
    if start > end:
        raise ValueError('Start month must not follow end month')
    return pd.period_range(start, end, freq='M')


def month_path(root, month):
    return Path(root) / f'era5_single_levels_{month.year}_{month.month:02d}_utc.zip'


def padding_path(root, month):
    previous = month.start_time - pd.Timedelta(days=1)
    return Path(root) / f'era5_single_levels_padding_{previous:%Y_%m_%d}_utc.zip'


def expected_times(month):
    # KST 01..24 == previous UTC 16 .. current UTC 15, inclusive.
    return pd.date_range(month.start_time - pd.Timedelta(hours=8),
                         (month + 1).start_time - pd.Timedelta(hours=8),
                         freq='h', inclusive='left')


def read_archive(path):
    """No extraction, pickle, implicit interpolation, expver merging or duplicate hours."""
    arrays = {}
    reference = None
    with zipfile.ZipFile(path) as archive:
        entries = [item for item in archive.infolist() if not item.is_dir()]
        if len(entries) > 100 or sum(item.file_size for item in entries) > 512 * 1024**2:
            raise ValueError('Archive exceeds the monthly safety limit')
        if archive.testzip() is not None:
            raise ValueError(f'ZIP CRC failure: {Path(path).name}')
        for item in entries:
            if not item.filename.endswith('.nc'):
                raise ValueError(f'Unexpected archive member: {item.filename}')
            with Dataset('era5-memory', mode='r', memory=archive.read(item)) as nc:
                time_name = 'valid_time' if 'valid_time' in nc.variables else 'time'
                tv = nc.variables[time_name]
                dates = num2date(tv[:], tv.units, calendar=getattr(tv, 'calendar', 'standard'),
                                 only_use_cftime_datetimes=False, only_use_python_datetimes=True)
                times = pd.DatetimeIndex(dates)
                lat = np.asarray(nc.variables['latitude'][:], dtype=float)
                lon = np.asarray(nc.variables['longitude'][:], dtype=float)
                if not len(times) or times.hasnans or times.has_duplicates or not times.equals(times.floor('h')):
                    raise ValueError('Missing, duplicate or non-hourly timestamps')
                if 'number' in nc.variables and np.any(nc.variables['number'][:] != 0):
                    raise ValueError('Ensemble data are not supported')
                if 'expver' in nc.variables:
                    versions = {str(x).strip().lstrip('0') for x in np.ravel(nc.variables['expver'][:])}
                    if versions != {'1'}:
                        raise ValueError(f'Expected final ERA5 (expver=1), found {versions}')
                order_t, order_y, order_x = np.argsort(times), np.argsort(lat), np.argsort(lon)
                times, lat, lon = times[order_t], lat[order_y], lon[order_x]
                for axis in (lat, lon):
                    if axis.ndim != 1 or len(axis) < 2 or not np.isfinite(axis).all() or not np.allclose(np.diff(axis), .25):
                        raise ValueError('Expected a regular 0.25-degree ERA5 grid')
                if reference is None:
                    reference = (times, lat, lon)
                elif not (times.equals(reference[0]) and np.array_equal(lat, reference[1]) and np.array_equal(lon, reference[2])):
                    raise ValueError('Variables use different time or spatial coordinates')
                for short, (_, units, *_rest) in VARIABLES.items():
                    if short not in nc.variables:
                        continue
                    var = nc.variables[short]
                    if short in arrays or var.units != units:
                        raise ValueError(f'Duplicate variable or unexpected units: {short}')
                    if var.dimensions != (time_name, 'latitude', 'longitude'):
                        raise ValueError(f'Unexpected dimensions for {short}: {var.dimensions}')
                    value = np.ma.asarray(var[:], dtype=np.float64).filled(np.nan)
                    arrays[short] = value[np.ix_(order_t, order_y, order_x)]
    if set(arrays) != set(VARIABLES) or reference is None:
        raise ValueError(f'Missing ERA5 variables: {sorted(set(VARIABLES) - set(arrays))}')
    return Hourly(*reference, arrays)


def area_weights(geo, lat, lon):
    """Area fractions; no centroid fallback and no renormalization of missing cells."""
    if geo.crs is None or geo.sgg_code.duplicated().any() or not geo.geometry.is_valid.all():
        raise ValueError('Invalid boundaries or CRS')
    cells = gpd.GeoDataFrame(geometry=[box(x-.125, y-.125, x+.125, y+.125)
                                      for y in lat for x in lon], crs='EPSG:4326').to_crs(6933)
    polygons = geo.to_crs(6933)
    rows, cols, values, coverage = [], [], [], []
    for row, polygon in enumerate(polygons.geometry):
        if polygon.is_empty or polygon.area <= 0:
            raise ValueError('Empty boundary')
        candidates = cells.sindex.query(polygon, predicate='intersects')
        fractions = [(int(col), polygon.intersection(cells.geometry.iloc[col]).area / polygon.area)
                     for col in candidates]
        total = sum(weight for _, weight in fractions)
        if not np.isclose(total, 1., atol=1e-7, rtol=0):
            raise ValueError(f'Grid does not fully cover {geo.sgg_code.iloc[row]}: {total:.8f}')
        coverage.append(total)
        for col, weight in fractions:
            if weight > 0:
                rows.append(row)
                cols.append(col)
                values.append(weight / total)  # rounding error only, after full-coverage test
    return csr_matrix((values, (rows, cols)), shape=(len(geo), len(lat)*len(lon))), coverage


def regional_hourly(hourly, weights):
    converted = {}
    valid = np.ones((len(hourly.times), len(hourly.lat)*len(hourly.lon)), dtype=bool)
    for short, (name, _, factor, offset, (lo, hi)) in VARIABLES.items():
        values = hourly.values[short].reshape(len(hourly.times), -1) * factor + offset
        valid &= np.isfinite(values) & (values >= lo) & (values <= hi)
        converted[name] = values
    converted['wind_speed_mean_ms'] = np.hypot(converted['u10_ms'], converted['v10_ms'])
    valid_regions = (weights @ (~valid).astype(float).T).T == 0
    result = {}
    for name, values in converted.items():
        regional = (weights @ np.where(valid, values, 0.).T).T
        regional[~valid_regions] = np.nan
        result[name] = regional
    return result, valid_regions


def daily_frame(month, hourly, geo, weights):
    expected = expected_times(month)
    if hourly.times.has_duplicates:
        raise ValueError('Duplicate timestamps across source files')
    locations = hourly.times.get_indexer(expected)
    present = locations >= 0
    result, valid_regions = regional_hourly(hourly, weights)
    days, n = month.days_in_month, len(geo)
    valid = np.zeros((len(expected), n), dtype=bool)
    valid[present] = valid_regions[locations[present]]
    valid_hours = valid.reshape(days, 24, n).sum(axis=1)
    hours = present.reshape(days, 24).sum(axis=1)
    good = valid_hours == 24
    frame = pd.DataFrame({'sgg_code': np.tile(geo.sgg_code.astype(str), days),
                          'sgg_name': np.tile(geo.sgg_name, days),
                          'date': np.repeat(pd.date_range(month.start_time, periods=days).strftime('%Y-%m-%d'), n),
                          'timezone': 'Asia/Seoul', 'hour_count': np.repeat(hours, n),
                          'valid_hours': valid_hours.ravel()})
    for name, values in result.items():
        aligned = np.full((len(expected), n), np.nan)
        aligned[present] = values[locations[present]]
        # Ordinary ERA5 tp is a preceding-one-hour accumulation: SUM, not diff.
        reduced = aligned.reshape(days, 24, n).sum(axis=1)
        if name != 'precipitation_mm':
            reduced /= 24
        good &= np.isfinite(reduced)
        if name in WEATHER_COLUMNS:
            _, _, _, _, (lo, hi) = next(v for v in VARIABLES.values() if v[0] == name)
            good &= (reduced >= lo) & (reduced <= hi)
        frame[name] = reduced.ravel()
    frame.loc[~good.ravel(), list(result)] = np.nan
    frame['quality_flag'] = np.where(good.ravel(), 'reanalysis', 'invalid_or_incomplete_weather')
    frame['source'] = SOURCE
    frame['aggregation'] = 'native_grid_polygon_area_weighted_mean'
    frame['schema_version'] = '3-cds-kst-hour-ending'
    frame['is_interpolated'] = False
    validate_keys(frame)
    return frame


def combine_hourly(parts):
    first = parts[0]
    for part in parts[1:]:
        if not (np.array_equal(first.lat, part.lat) and np.array_equal(first.lon, part.lon)):
            raise ValueError('Spatial grid changes between archives')
    times = first.times.append([part.times for part in parts[1:]])
    if times.has_duplicates:
        raise ValueError('Duplicate timestamps across source files')
    order = np.argsort(times)
    return Hourly(times[order], first.lat, first.lon,
                  {key: np.concatenate([part.values[key] for part in parts])[order] for key in VARIABLES})


def convert(start='2018-01', end='2025-12', raw=RAW, output=OUTPUT, allow_incomplete=False):
    months = month_periods(start, end)
    output = Path(output)
    # All source months are required even for draft output; draft allows missing boundary hours.
    missing = [str(month_path(raw, m)) for m in months if not month_path(raw, m).is_file()]
    if missing:
        raise ValueError(f'Missing {len(missing)} monthly archives; first: {missing[0]}')
    previous_path = month_path(raw, months[0] - 1)
    if not previous_path.is_file():
        previous_path = padding_path(raw, months[0])
    if not previous_path.is_file() and not allow_incomplete:
        raise ValueError(f'Missing leading UTC padding: {previous_path.name}')
    geo = boundaries()
    boundary = fingerprint(DATA / 'static/sgg.geojson')
    records, all_frames = [], []
    previous = read_archive(previous_path) if previous_path.is_file() else None
    weights = None
    grid = None
    output.mkdir(parents=True, exist_ok=True)
    for month in months:
        path = month_path(raw, month)
        current = read_archive(path)
        # A monthly archive must contain precisely that UTC month, not merely plausible dates.
        expected_utc = pd.date_range(month.start_time, (month+1).start_time, freq='h', inclusive='left')
        if not current.times.equals(expected_utc):
            raise ValueError(f'Incomplete or mislabeled UTC month: {path.name}')
        combined = combine_hourly(([previous] if previous is not None else []) + [current])
        if weights is None:
            weights, coverage = area_weights(geo, current.lat, current.lon)
            grid = (current.lat, current.lon)
        elif not (np.array_equal(grid[0], current.lat) and np.array_equal(grid[1], current.lon)):
            raise ValueError('Spatial grid changes between months')
        frame = daily_frame(month, combined, geo, weights)
        bad = int(frame.quality_flag.ne('reanalysis').sum())
        if bad and not allow_incomplete:
            raise ValueError(f'{month}: {bad} incomplete/invalid region-days; no final CSV published')
        suffix = '.partial.csv' if bad else '.csv'
        target = output / f'era5_sgg_daily_kst_{month.year}_{month.month:02d}{suffix}'
        frame['boundary_sha256'] = boundary['sha256']
        sources = [fingerprint(p) for p in ([previous_path] if previous is not None else []) + [path]]
        frame['raw_source_files'] = ';'.join(Path(p['source_file']).name for p in sources)
        temporary = target.with_suffix(target.suffix + '.part')
        frame.to_csv(temporary, index=False, encoding='utf-8-sig', float_format='%.8f')
        temporary.replace(target)
        record = {'month': str(month), 'rows': len(frame), 'valid_rows': len(frame)-bad,
                  'invalid_rows': bad, 'sources': sources, 'output': fingerprint(target)}
        write_json(target.with_suffix('.json'), record)
        records.append(record)
        all_frames.append(frame)
        print(f'Converted {month}: {len(frame)-bad:,}/{len(frame):,} valid region-days', flush=True)
        previous, previous_path = current, path
    full = pd.concat(all_frames, ignore_index=True)
    validate_keys(full)
    invalid = int(full.quality_flag.ne('reanalysis').sum())
    suffix = '.partial.csv' if invalid else '.csv'
    target = output / f'era5_sgg_daily_kst_{months[0]}_{months[-1]}{suffix}'
    temporary = target.with_suffix(target.suffix + '.part')
    full.to_csv(temporary, index=False, encoding='utf-8-sig', float_format='%.8f')
    temporary.replace(target)
    report = {'source': SOURCE, 'timezone': 'Asia/Seoul', 'day_convention': '01:00..24:00 KST hour-ending',
              'start': full.date.min(), 'end': full.date.max(), 'regions': len(geo), 'rows': len(full),
              'valid_rows': len(full)-invalid, 'invalid_rows': invalid, 'complete': invalid == 0,
              'boundary': boundary, 'minimum_area_coverage': min(coverage),
              'maximum_area_coverage': max(coverage), 'months': records, 'output': fingerprint(target),
              'limitations': ['Reanalysis, not station observations', 'Fixed boundary vintage',
                              '0.25-degree native resolution; not district-scale downscaling',
                              'Weather readiness is not policy-effect validation']}
    write_json(target.with_suffix('.quality.json'), report)
    print(json.dumps({k: report[k] for k in ('start', 'end', 'rows', 'valid_rows', 'complete', 'output')},
                     ensure_ascii=False, indent=2), flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--start', default='2018-01')
    parser.add_argument('--end', default='2025-12')
    parser.add_argument('--raw', type=Path, default=RAW)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--allow-incomplete', action='store_true', help='Draft only: invalid days remain blank and use .partial.csv')
    args = parser.parse_args()
    convert(args.start, args.end, args.raw, args.output, args.allow_incomplete)


if __name__ == '__main__':
    main()
