"""GFAS v1.2 emission proxies, never contemporaneous smoke concentrations.

UTC emission day D first enters target KST midnight D+2. Receptor wind is
previous-KST-day ERA5, not a verified operational forecast or trajectory. Heights
are excluded until their datum and availability are resolved. Monthly staging
can run during collection; the training-ready artifact requires all 96 months.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
import xarray as xr
from threadpoolctl import threadpool_limits

from .common import DATA, PROCESSED, ROOT, fingerprint, validate_keys, write_frame
from . import gfas_collect as collector
from .improvement_features import geometry_table

OUT = PROCESSED / 'gfas_v12/features_v1'
FEATURES = ['gfas_local_kg_lag2', 'gfas_near100_kg_lag2',
            'gfas_regional_weighted_kg_lag2', 'gfas_upwind_weighted_kg_lag2']
START, END = '2018-01-01', '2025-12-03'


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def cell_areas(latitude, longitude):
    """0.1-degree grid-cell areas in the same EPSG:6933 as district integration."""
    lat, lon = np.asarray(latitude), np.asarray(longitude)
    transform = Transformer.from_crs(4326, 6933, always_xy=True)
    west, _ = transform.transform(lon-.05, np.zeros(len(lon)))
    east, _ = transform.transform(lon+.05, np.zeros(len(lon)))
    _, south = transform.transform(np.zeros(len(lat)), lat-.05)
    _, north = transform.transform(np.zeros(len(lat)), lat+.05)
    areas = (north-south)[:, None] * (east-west)[None, :]
    if not np.isfinite(areas).all() or (areas <= 0).any():
        raise ValueError('Invalid grid-cell areas')
    return areas


def weighted_mass(mass, weight):
    """Do not renormalize missing emissions or silently impute them as zero."""
    mass, weight = np.asarray(mass), np.asarray(weight)
    if np.isinf(mass).any() or (mass < 0).any() or not np.isfinite(weight).all() or (weight < 0).any():
        raise ValueError('Invalid masses or weights')
    missing = ~np.isfinite(mass)
    total = weight @ np.where(missing, 0., mass)
    return np.where((weight > 0) @ missing.astype(float) > 0, np.nan, total)


def directional_weight(east, north, distance, u, v):
    """Positive wind dot source-to-receptor vector; calm <0.5 m/s isotropic."""
    speed = np.hypot(u, v)
    dot = u[:, None]*east + v[:, None]*north
    direction = np.maximum(dot / np.maximum(speed[:, None]*distance, 1e-9), 0.)**2
    direction[(speed < .5), :] = 1.
    # A collocated grid centre is not assigned zero merely because direction is undefined.
    direction = np.where(distance < 1e-8, 1., direction)
    direction[~np.isfinite(speed), :] = 0.
    return direction, np.isfinite(speed)


def regional_proxies(flux, latitude, longitude, regions, u, v):
    """Distance-weighted emissions inside the fixed East Asia box, NOT a CTM.

    u/v shape: days x receptors. Selecting active OR missing cells is exact for
    these sums; finite zero cells contribute nothing and are never dropped from
    quality checks (the collector validates every cell first).
    """
    flux = np.asarray(flux, dtype=float)
    if flux.shape != (len(u), len(latitude), len(longitude)) or u.shape != v.shape or u.shape[1] != len(regions):
        raise ValueError('Emission/wind dimensions differ')
    if np.isinf(flux).any() or (flux < 0).any():
        raise ValueError('Invalid emission flux')
    flat = flux.reshape(len(flux), -1)
    selected = ((flat > 0) | np.isnan(flat)).any(axis=0)
    grid_lon, grid_lat = np.meshgrid(longitude, latitude)
    src_lat, src_lon = grid_lat.ravel()[selected], grid_lon.ravel()[selected]
    mass = flat[:, selected] * cell_areas(latitude, longitude).ravel()[selected] * 86400
    lat, lon = regions.latitude.to_numpy(), regions.longitude.to_numpy()
    north = (lat[:, None]-src_lat[None, :])*111.2
    east = (lon[:, None]-src_lon[None, :])*111.2*np.cos(np.deg2rad((lat[:, None]+src_lat[None, :])/2))
    distance = np.hypot(north, east)
    near = (distance <= 100).astype(float)
    base = np.exp(-distance/300)*(distance <= 1000)
    result = np.empty((len(flux), len(regions), 3))
    with threadpool_limits(limits=4):
        for day in range(len(flux)):
            direction, valid_wind = directional_weight(east, north, distance, u[day], v[day])
            result[day, :, 0] = weighted_mass(mass[day], near)
            result[day, :, 1] = weighted_mass(mass[day], base)
            result[day, :, 2] = np.where(valid_wind, weighted_mass(mass[day], base*direction), np.nan)
    return result


def source_lineage(tag, request, panel_stamp, regions_stamp):
    raw = collector.RAW / f'gfas_{tag}.nc'
    state = read_json(raw.with_suffix('.collection.json'))
    csv = collector.OUT / f'gfas_{tag}_sgg_utc.csv'
    quality = read_json(collector.OUT / f'gfas_{tag}_quality.json')
    if state.get('state') != 'verified' or state.get('request') != request:
        raise ValueError('Month is not verified for the exact request')
    if fingerprint(raw)['sha256'] != state['sha256'] or quality['source_sha256'] != state['sha256']:
        raise ValueError('Raw source provenance mismatch')
    if quality['csv']['sha256'] != fingerprint(csv)['sha256'] or quality['boundary_sha256'] != regions_stamp['sha256']:
        raise ValueError('District conversion provenance mismatch')
    if quality['code_sha256'] != fingerprint(collector.__file__)['sha256']:
        raise ValueError('Collector code changed since conversion')
    for name, digest in quality['helper_hashes'].items():
        if fingerprint(Path(collector.__file__).with_name(name+'.py'))['sha256'] != digest:
            raise ValueError('Conversion helper changed')
    return {'raw':fingerprint(raw), 'csv':fingerprint(csv),
            'quality':fingerprint(collector.OUT / f'gfas_{tag}_quality.json'),
            'request':request, 'panel':panel_stamp, 'boundary':regions_stamp,
            'feature_code':fingerprint(__file__),
            'geometry_code':fingerprint(Path(__file__).with_name('improvement_features.py')),
            'request_id':state['request_id']}


def build_month(tag, request, panel, regions, panel_stamp, boundary_stamp):
    lineage = source_lineage(tag, request, panel_stamp, boundary_stamp)
    target, meta = OUT / f'{tag}.parquet', OUT / f'{tag}.json'
    if target.exists():
        saved = read_json(meta)
        if saved['lineage'] != lineage or saved['output']['sha256'] != fingerprint(target)['sha256']:
            raise ValueError('Existing features changed; use a new version')
        return saved
    first, last = request['date'][0].split('/')
    dates = pd.date_range(first, last)
    target_dates = dates + pd.Timedelta(days=2)
    # Source day D can first be used at KST D+2; only wind at KST D+1 enters.
    wind_keys = pd.MultiIndex.from_product([target_dates-pd.Timedelta(days=1), regions.sgg_code], names=['date','sgg_code'])
    wind = panel.set_index(['date','sgg_code'])[['u10_ms','v10_ms']].reindex(wind_keys)
    with xr.open_dataset(collector.RAW / f'gfas_{tag}.nc') as ds:
        collector.regional_contract(ds, request)
        values = regional_proxies(ds.pm2p5fire.values, ds.latitude.values, ds.longitude.values,
                                  regions, wind.u10_ms.to_numpy().reshape(len(dates), -1),
                                  wind.v10_ms.to_numpy().reshape(len(dates), -1))
    local = pd.read_csv(collector.OUT / f'gfas_{tag}_sgg_utc.csv', dtype={'sgg_code':str}, parse_dates=['emission_date_utc'])
    local['date'] = local.emission_date_utc + pd.Timedelta(days=2)
    keys = pd.MultiIndex.from_product([target_dates, regions.sgg_code], names=['date','sgg_code'])
    frame = keys.to_frame(index=False)[['sgg_code','date']]
    frame['gfas_local_kg_lag2'] = local.set_index(['date','sgg_code']).pm25_emission_kg_utc_day.reindex(keys).to_numpy()
    for i, name in enumerate(FEATURES[1:]):
        frame[name] = values[:, :, i].ravel()
    frame['gfas_source_present_lag2'] = 1
    validate_keys(frame)
    write_frame(target, frame)
    saved = {'lineage':lineage, 'output':fingerprint(target), 'rows':len(frame),
             'target_start':str(frame.date.min().date()), 'target_end':str(frame.date.max().date()),
             'missing':{col:int(frame[col].isna().sum()) for col in FEATURES},
             'height_features_used':False, 'operational_availability_validated':False}
    collector.atomic_json(meta, saved)
    print(f'GFAS features staged: {tag} ({len(frame)} rows)', flush=True)
    return saved


def attach_features(keys, available):
    """Uncollected days stay NaN with a separate source-present flag, never zero fire."""
    validate_keys(keys)
    validate_keys(available)
    out = keys[['sgg_code','date']].merge(available, on=['sgg_code','date'], how='left', validate='one_to_one')
    out['gfas_source_present_lag2'] = out.gfas_source_present_lag2.fillna(0).astype('int8')
    return out


def build(require_complete=False):
    OUT.mkdir(parents=True, exist_ok=True)
    panel_path = PROCESSED / 'model_panel.parquet'
    panel_stamp, boundary_stamp = fingerprint(panel_path), fingerprint(DATA / 'static/sgg.geojson')
    panel = pd.read_parquet(panel_path, columns=['sgg_code','date','u10_ms','v10_ms'])
    validate_keys(panel)
    regions = geometry_table().sort_values('sgg_code').reset_index(drop=True)
    ready, pending = [], []
    for tag, request in collector.jobs(START, END):
        # Final quality sidecar is the commit marker of a converted month.
        if not (collector.OUT / f'gfas_{tag}_quality.json').exists():
            pending.append(tag)
            continue
        ready.append(build_month(tag, request, panel, regions, panel_stamp, boundary_stamp))
    status = {'staged_months':len(ready), 'required_months':96, 'pending':pending,
              'training_ready':not pending, 'model_updated':False,
              'checked_at':pd.Timestamp.now(tz='UTC').isoformat()}
    if pending:
        collector.atomic_json(OUT / 'build_status.json', status)
        if require_complete:
            raise ValueError(f'GFAS collection incomplete: {len(ready)}/96; model fitting refused')
        return status
    available = pd.concat([pd.read_parquet(OUT / f'{tag}.parquet') for tag, _ in collector.jobs(START, END)], ignore_index=True)
    validate_keys(available)
    if len(available) != len(regions)*len(pd.date_range(START, END)):
        raise ValueError('Incomplete feature date/district product')
    frame = attach_features(panel, available)
    target = OUT / 'gfas_historic_lagged.parquet'
    if target.exists():
        pd.testing.assert_frame_equal(pd.read_parquet(target), frame, check_exact=True)
    else:
        write_frame(target, frame)
    status.update(output=fingerprint(target), rows=len(frame),
        source_absent_rows=int(frame.gfas_source_present_lag2.eq(0).sum()),
        missing={col:int(frame[col].isna().sum()) for col in FEATURES}, months=ready,
        convention='UTC D emissions eligible for KST D+2; receptor wind KST D+1; no heights',
        scope='Distance/directional emission proxies within 110..135E,25..45N; not trajectories or concentrations')
    collector.atomic_json(OUT / 'build_status.json', status)
    print(json.dumps({k:v for k,v in status.items() if k not in ('months','pending')}), flush=True)
    return status


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--require-complete', action='store_true')
    build(parser.parse_args().require_complete)
