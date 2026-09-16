"""Audit all collected GFAS months with independent overlay/mass arithmetic.

No credentials, downloads, fitting, or PM targets are read. Completed-month audit
records are reused only after their source/code hashes are rechecked. A complete
pass additionally requires all 96 months, the combined CSV and model input gate.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from shapely.geometry import box
import xarray as xr

from .common import DATA, PROCESSED, fingerprint, validate_keys
from . import gfas_collect as collector, gfas_features as features

OUT = PROCESSED / 'gfas_v12/audit_v2'


def check_csv(frame, dates, codes):
    """Reject any missing/repeated district-day or inconsistent time/value field."""
    required = {'sgg_code', 'emission_date_utc', 'period_end_utc',
                'earliest_kst_midnight_target_date', 'pm25_flux_kg_m2_s',
                'pm25_emission_kg_utc_day', 'complete_spatial_coverage'}
    if not required <= set(frame):
        raise ValueError('Missing GFAS CSV columns')
    frame = frame.copy()
    frame['emission_date_utc'] = pd.to_datetime(frame.emission_date_utc)
    validate_keys(frame, ('sgg_code', 'emission_date_utc'))
    expected = pd.MultiIndex.from_product([pd.DatetimeIndex(dates), codes], names=['emission_date_utc', 'sgg_code'])
    indexed = frame.set_index(['emission_date_utc', 'sgg_code'])
    if len(indexed) != len(expected) or len(expected.difference(indexed.index)):
        raise ValueError('GFAS CSV district/day product differs')
    frame = indexed.reindex(expected).reset_index()
    period_end = pd.to_datetime(frame.period_end_utc, utc=True).dt.tz_localize(None)
    target_day = pd.to_datetime(frame.earliest_kst_midnight_target_date)
    if not period_end.eq(frame.emission_date_utc + pd.Timedelta(days=1)).all():
        raise ValueError('GFAS UTC period-end offset differs')
    if not target_day.eq(frame.emission_date_utc + pd.Timedelta(days=2)).all():
        raise ValueError('GFAS D+2 target offset differs')
    values = frame[['pm25_flux_kg_m2_s', 'pm25_emission_kg_utc_day']].to_numpy(dtype=float)
    if np.isinf(values).any() or (values < 0).any():
        raise ValueError('Invalid GFAS flux or mass')
    if not np.array_equal(np.isnan(values[:, 0]), np.isnan(values[:, 1])):
        raise ValueError('GFAS flux/mass missingness differs')
    if not np.array_equal(frame.complete_spatial_coverage.to_numpy(), np.isfinite(values[:, 0])):
        raise ValueError('GFAS coverage flag differs from missingness')
    return frame


def check_combined_csv(path, monthly_rows, dates, codes):
    # The collector writes the repr of floats parsed from the monthly CSVs.
    # A second default C-parser pass can move that repr by one ULP. Round-trip
    # parsing reconstructs the exact stored floats without relaxing comparisons.
    stored = check_csv(pd.read_csv(path, dtype={'sgg_code': str}, float_precision='round_trip'), dates, codes)
    pd.testing.assert_frame_equal(stored, monthly_rows, check_exact=True)
    return stored


def overlay_kernel(geo):
    """Independent whole-layer overlay, rather than collector polygon_weights()."""
    lat, lon = 38.95 - np.arange(70) * .1, 124.05 + np.arange(80) * .1
    cells = gpd.GeoDataFrame({'cell': np.arange(len(lat) * len(lon))},
        geometry=[box(x-.05, y-.05, x+.05, y+.05) for y in lat for x in lon], crs=4326).to_crs(6933)
    districts = geo[['sgg_code', 'geometry']].copy().to_crs(6933)
    districts['region'] = np.arange(len(districts))
    clipped = gpd.overlay(cells, districts, how='intersection', keep_geom_type=False)
    area = clipped.area.to_numpy()
    positive = area > 0
    matrix = csr_matrix((area[positive], (clipped.region.to_numpy()[positive], clipped.cell.to_numpy()[positive])),
                        shape=(len(geo), len(cells)))
    region_area = districts.area.to_numpy()
    np.testing.assert_allclose(np.asarray(matrix.sum(axis=1)).ravel(), region_area, rtol=1e-8, atol=.01)
    return matrix, region_area


def overlay_recompute(flux, matrix, region_area):
    flat = np.asarray(flux, dtype=float).reshape(len(flux), -1)
    absent = np.asarray(matrix @ (~np.isfinite(flat)).T) > 0
    weighted = np.asarray(matrix @ np.nan_to_num(flat, nan=0).T)
    weighted[absent] = np.nan
    return (weighted / region_area[:, None]).T, (weighted * 86400).T


def spatial_sample(ds, staged, regions, winds):
    """One high-signal receptor/day per month; no PM outcome selects the sample."""
    valid = staged.gfas_regional_weighted_kg_lag2.notna()
    row = staged.loc[staged.loc[valid, 'gfas_regional_weighted_kg_lag2'].idxmax()] if valid.any() else staged.iloc[0]
    source_day = row.date - pd.Timedelta(days=2)
    wind = winds.loc[(row.date - pd.Timedelta(days=1), row.sgg_code)]
    lat, lon = regions.loc[row.sgg_code, ['latitude', 'longitude']]
    flux = ds.pm2p5fire.sel(valid_time=source_day + pd.Timedelta(days=1)).values
    iy, ix = np.where((flux > 0) | np.isnan(flux))
    y, x = ds.latitude.values[iy], ds.longitude.values[ix]
    areas = gpd.GeoSeries([box(px-.05, py-.05, px+.05, py+.05) for px, py in zip(x, y)], crs=4326).to_crs(6933).area.to_numpy()
    masses = flux[iy, ix] * areas * 86400
    terms = [[], [], []]
    speed = math.hypot(wind.u10_ms, wind.v10_ms)
    for sy, sx, mass in zip(y, x, masses):
        north = (lat - sy) * 111.2
        east = (lon - sx) * 111.2 * math.cos(math.radians((lat + sy) / 2))
        distance = math.hypot(north, east)
        if distance <= 100:
            terms[0].append(float(mass))
        if distance <= 1000:
            weight = math.exp(-distance / 300)
            terms[1].append(float(mass * weight))
            direction = (1. if speed < .5 or distance < 1e-8 else
                         max((wind.u10_ms * east + wind.v10_ms * north) / (speed * distance), 0.) ** 2)
            if direction > 0:
                terms[2].append(float(mass * weight * direction))
    expected = np.array([math.fsum(t) for t in terms])
    if not np.isfinite(speed):
        expected[2] = np.nan
    np.testing.assert_allclose(row[features.FEATURES[1:]].to_numpy(dtype=float), expected,
                               rtol=1e-8, atol=1e-7, equal_nan=True)
    return {'sgg_code': row.sgg_code, 'target_date': str(row.date.date()),
            'source_utc_day': str(source_day.date()),
            'wind_kst_day': str((row.date - pd.Timedelta(days=1)).date()),
            'independent_values_kg': [float(v) if np.isfinite(v) else None for v in expected], 'passed': True}


def audit(require_complete=False):
    plan = collector.jobs(features.START, features.END)
    geo = collector.boundaries().sort_values('sgg_code').reset_index(drop=True)
    centers = geo.to_crs(5179).centroid.to_crs(4326)
    regions = pd.DataFrame({'latitude': centers.y.to_numpy(), 'longitude': centers.x.to_numpy()}, index=geo.sgg_code)
    panel_path = PROCESSED / 'model_panel.parquet'
    panel = pd.read_parquet(panel_path, columns=['sgg_code', 'date', 'u10_ms', 'v10_ms'])
    winds = panel.set_index(['date', 'sgg_code'])
    panel_stamp, boundary_stamp = fingerprint(panel_path), fingerprint(DATA / 'static/sgg.geojson')
    code = fingerprint(__file__)
    records, pending, combined_parts = [], [], []
    kernel = None
    for tag, request in plan:
        if not (collector.OUT / f'gfas_{tag}_quality.json').exists() or not (features.OUT / f'{tag}.json').exists():
            pending.append(tag)
            continue
        lineage = features.source_lineage(tag, request, panel_stamp, boundary_stamp)
        staged_path = features.OUT / f'{tag}.parquet'
        staged_meta = features.read_json(staged_path.with_suffix('.json'))
        stamp = {'lineage': lineage, 'staged': fingerprint(staged_path), 'audit_code': code,
                 'staged_meta': fingerprint(staged_path.with_suffix('.json'))}
        if staged_meta['lineage'] != lineage or staged_meta['output']['sha256'] != stamp['staged']['sha256']:
            raise ValueError('Staged feature provenance differs: ' + tag)
        dates = pd.date_range(*request['date'][0].split('/'))
        csv = check_csv(pd.read_csv(collector.OUT / f'gfas_{tag}_sgg_utc.csv', dtype={'sgg_code': str}), dates, geo.sgg_code)
        combined_parts.append(csv)
        cached_path = OUT / f'{tag}.json'
        if cached_path.exists():
            previous = features.read_json(cached_path)
            if previous['inputs'] != stamp:
                raise ValueError('Audit evidence changed; use a new audit version: ' + tag)
            records.append(previous)
            continue
        if kernel is None:
            kernel = overlay_kernel(geo)
        with xr.open_dataset(collector.RAW / f'gfas_{tag}.nc') as ds:
            _, checks = collector.regional_contract(ds, request)
            quality = features.read_json(collector.OUT / f'gfas_{tag}_quality.json')
            state = features.read_json((collector.RAW / f'gfas_{tag}.nc').with_suffix('.collection.json'))
            if quality['checks'] != checks or state['checks'] != checks or quality['request_id'] != state['request_id']:
                raise ValueError('Raw value checks or request provenance differ: ' + tag)
            local = ds.pm2p5fire.sel(latitude=slice(39, 32), longitude=slice(124, 132)).values
            mean, mass = overlay_recompute(local, *kernel)
            np.testing.assert_allclose(mean.ravel(), csv.pm25_flux_kg_m2_s, rtol=1e-8, atol=1e-20, equal_nan=True)
            np.testing.assert_allclose(mass.ravel(), csv.pm25_emission_kg_utc_day, rtol=1e-8, atol=1e-7, equal_nan=True)
            staged = pd.read_parquet(staged_path).sort_values(['date', 'sgg_code']).reset_index(drop=True)
            validate_keys(staged)
            expected = csv[['sgg_code', 'emission_date_utc']].rename(columns={'emission_date_utc': 'date'})
            expected['date'] += pd.Timedelta(days=2)
            pd.testing.assert_frame_equal(staged[['sgg_code', 'date']], expected[['sgg_code', 'date']])
            np.testing.assert_allclose(staged.gfas_local_kg_lag2, csv.pm25_emission_kg_utc_day, rtol=0, atol=0, equal_nan=True)
            if not staged.gfas_source_present_lag2.eq(1).all():
                raise ValueError('Collected source is not marked present')
            sample = spatial_sample(ds, staged, regions, winds)
        record = {'month': tag, 'inputs': stamp, 'days': len(dates), 'rows': len(csv),
                  'raw_checks': checks, 'utc_end_and_d2_keys_exact': True,
                  'all_local_rows_independent_overlay_passed': True,
                  'local_feature_csv_exact': True, 'spatial_sample': sample,
                  'requested_but_absent_variables': quality['requested_but_absent_variables'],
                  'positive_flux_zero_heights': quality['positive_flux_zero_heights'],
                  'missing_local_flux_rows': int(csv.pm25_flux_kg_m2_s.isna().sum()),
                  'checked_at': pd.Timestamp.now(tz='UTC').isoformat()}
        collector.atomic_json(cached_path, record)
        records.append(record)
        print(f'Audited GFAS {tag}: {len(csv)} rows; full overlay + spatial sample passed', flush=True)
    full = None
    if not pending:
        combined = pd.concat(combined_parts, ignore_index=True)
        target = collector.OUT / f'gfas_sgg_utc_{features.START}_{features.END}.csv'
        stored = check_combined_csv(target, combined, pd.date_range(features.START, features.END), geo.sgg_code)
        progress = features.read_json(collector.OUT / 'collection_progress.json')
        if (progress['state'] != 'complete' or progress['completed_months'] != 96
                or progress['combined']['sha256'] != fingerprint(target)['sha256']):
            raise ValueError('Collection completion marker differs')
        from .model_gfas import require_ready, verified_control
        ready = require_ready()
        full_frame = pd.read_parquet(features.OUT / 'gfas_historic_lagged.parquet')
        available = pd.concat([pd.read_parquet(features.OUT / f'{tag}.parquet') for tag, _ in plan], ignore_index=True)
        pd.testing.assert_frame_equal(full_frame, features.attach_features(panel, available), check_exact=True)
        expected_missing = ~full_frame.date.between('2018-01-03', '2025-12-05')
        if len(full_frame) != 730500 or expected_missing.sum() != 7000:
            raise ValueError('Final historical date coverage differs')
        np.testing.assert_array_equal(full_frame.gfas_source_present_lag2.eq(0), expected_missing)
        if not full_frame.loc[expected_missing, features.FEATURES].isna().all().all():
            raise ValueError('Unavailable source days were not left missing')
        full = {'combined': fingerprint(target), 'combined_rows': len(stored),
                'features': ready['output'], 'feature_rows': len(full_frame),
                'source_absent_rows': int(expected_missing.sum()), 'training_ready': True,
                'v4_frozen_hashes_unchanged': len(verified_control()['files'])}
    result = {'checked_at': pd.Timestamp.now(tz='UTC').isoformat(), 'required_months': 96,
              'audited_months': len(records), 'audited_days': sum(r['days'] for r in records),
              'audited_rows': sum(r['rows'] for r in records), 'pending': pending,
              'collection_and_features_complete': full is not None, 'full_checks': full,
              'raw_checks': {v: {k: sum(r['raw_checks'].get(v, {}).get(k, 0) for r in records)
                                  for k in ['missing', 'negative', 'infinite', 'positive']}
                             for v in ['pm2p5fire', 'apt', 'mami', 'apb']},
              'requested_missing_height_months': [r['month'] for r in records if r['requested_but_absent_variables']],
              'missing_local_flux_rows': sum(r['missing_local_flux_rows'] for r in records),
              'independent_spatial_samples': len(records), 'audit_code': code,
              'model_updated': False, 'height_datum_verified': False,
              'operational_availability_validated': False,
              'scope': 'Data/provenance/arithmetic checks; not true emission accuracy or prediction validation'}
    collector.atomic_json(OUT / 'audit_status.json', result)
    print({k: v for k, v in result.items() if k not in ('pending', 'raw_checks')}, flush=True)
    if require_complete and pending:
        raise ValueError(f'GFAS audit incomplete: {len(records)}/96')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--require-complete', action='store_true')
    audit(parser.parse_args().require_complete)
