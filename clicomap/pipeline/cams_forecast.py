"""Issue-cycle-preserving CAMS PM2.5 collection and fixed-district aggregation.

00 UTC origin D -> hours 16..39 -> target D+1 KST hour labels 01..24.
Nominal 10 UTC release is not proof of historical ADS arrival before 21 KST.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile
import time
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from shapely.geometry import box
import xarray as xr

from .common import DATA, PROCESSED, boundaries, fingerprint, write_frame, write_json, validate_keys
from .gfas_collect import make_client, atomic_json

RAW = DATA / 'raw/forecast_readiness_v1/cams_history'
OUT = PROCESSED / 'forecast_readiness_v1/cams_history'
DATASET = 'cams-global-atmospheric-composition-forecasts'


def request_for(start, end):
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    if a.tz is not None or b.tz is not None or a != a.normalize() or b != b.normalize() or a > b:
        raise ValueError('Invalid origin dates')
    if a < pd.Timestamp('2017-12-31') or b > pd.Timestamp('2025-12-30'):
        raise ValueError('Only origins needed for already-inspected 2018-2025 targets')
    return {'date': [f'{a:%Y-%m-%d}/{b:%Y-%m-%d}'], 'time': ['00:00'], 'type': ['forecast'],
            'leadtime_hour': [str(h) for h in range(16, 40)], 'variable': ['particulate_matter_2.5um'],
            'area': [39, 124, 33, 132], 'data_format': 'netcdf_zip'}


def district_weights(geo, lat, lon):
    lat, lon = np.asarray(lat), np.asarray(lon)
    if len(lat) < 2 or len(lon) < 2 or not np.allclose(np.diff(lat), -.4) or not np.allclose(np.diff(lon), .4):
        raise ValueError('Expected native regular 0.4-degree ADS grid')
    cells = gpd.GeoDataFrame(geometry=[box(x - .2, y - .2, x + .2, y + .2) for y in lat for x in lon], crs=4326).to_crs(6933)
    polygons = geo.to_crs(6933)
    rows, cols, values, coverage = [], [], [], []
    for i, polygon in enumerate(polygons.geometry):
        ids = cells.sindex.query(polygon, predicate='intersects')
        areas = cells.geometry.iloc[ids].intersection(polygon).area.to_numpy()
        total = areas.sum() / polygon.area
        if not np.isclose(total, 1, atol=1e-7, rtol=0):
            raise ValueError('Grid does not fully cover district ' + str(geo.sgg_code.iloc[i]))
        good = areas > 0
        rows.extend([i] * int(good.sum())); cols.extend(ids[good]); values.extend(areas[good] / areas.sum())
        coverage.append(float(total))
    return csr_matrix((values, (rows, cols)), shape=(len(geo), len(lat) * len(lon))), coverage


def convert(path, request, output):
    output = Path(output)
    if output.exists():
        raise FileExistsError('Converted forecast exists')
    a, b = request['date'][0].split('/')
    if request != request_for(a, b):
        raise ValueError('Request contract differs')
    origins = pd.date_range(a, b)
    geo = boundaries()
    with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as folder:
        names = [n for n in z.namelist() if n.endswith('.nc')]
        if len(names) != 1:
            raise ValueError('Expected one surface NetCDF member')
        source = Path(folder) / 'forecast.nc'
        source.write_bytes(z.read(names[0]))
        with xr.open_dataset(source) as ds:
            if set(ds.data_vars) != {'pm2p5'}:
                raise ValueError('Unexpected forecast variables')
            arr = ds.pm2p5
            if arr.attrs.get('GRIB_dataType') != 'fc' or arr.attrs.get('GRIB_paramId') != 210073 or arr.attrs.get('units') != 'kg m**-3':
                raise ValueError('Wrong forecast type, parameter or concentration unit')
            actual = pd.DatetimeIndex(ds.forecast_reference_time.values)
            hours = ds.forecast_period.values / np.timedelta64(1, 'h')
            if not actual.equals(origins) or not np.array_equal(hours, np.arange(16, 40)):
                raise ValueError('Forecast origins or lead hours differ from request')
            expected = origins.values[:, None] + np.arange(16, 40)[None, :] * np.timedelta64(1, 'h')
            vt = ds.valid_time.transpose('forecast_reference_time', 'forecast_period').values
            np.testing.assert_array_equal(vt, expected)
            weights, coverage = district_weights(geo, ds.latitude.values, ds.longitude.values)
            data = arr.transpose('forecast_reference_time', 'forecast_period', 'latitude', 'longitude').values
            if np.isinf(data).any() or (data[np.isfinite(data)] < 0).any():
                raise ValueError('Invalid forecast concentration')
            flat = data.reshape(len(origins) * 24, -1)
            present = (weights @ (~np.isfinite(flat)).astype(float).T).T == 0
            hourly = (weights @ np.nan_to_num(flat).T).T * 1e9  # kg/m3 -> ug/m3
            hourly[~present] = np.nan
            daily = hourly.reshape(len(origins), 24, len(geo)).mean(axis=1)
    frame = pd.DataFrame({'sgg_code': np.tile(geo.sgg_code.astype(str), len(origins)),
        'date': np.repeat(origins + pd.Timedelta(days=1), len(geo)),
        'forecast_origin_utc': np.repeat(origins.tz_localize('UTC'), len(geo)),
        'nominal_release_utc': np.repeat(origins.tz_localize('UTC') + pd.Timedelta(hours=10), len(geo)),
        'cams_pm25_forecast': daily.reshape(-1), 'historical_arrival_verified': False})
    validate_keys(frame)
    write_frame(output, frame)
    report = {'source': fingerprint(path), 'request': request, 'output': fingerprint(output),
        'code': fingerprint(__file__), 'boundary': fingerprint(DATA / 'static/sgg.geojson'),
        'rows': len(frame), 'missing': int(frame.cams_pm25_forecast.isna().sum()),
        'min_polygon_coverage': min(coverage), 'hours_per_target': 24, 'unit': 'ug/m3',
        'scope': 'Archived forecast with known initialization and nominal schedule; actual historical arrival unverified'}
    write_json(output.with_suffix('.json'), report)
    return report


def fetch(request, path, client):
    state_path = path.with_suffix('.collection.json')
    state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
    if state and state['request'] != request:
        raise ValueError('Saved request changed')
    if path.exists():
        if fingerprint(path)['sha256'] != state.get('file', {}).get('sha256'):
            raise ValueError('Source provenance missing or changed')
        return
    if state.get('state') == 'submission_uncertain' and not state.get('request_id'):
        raise ValueError('Uncertain submission must be inspected before retry')
    if state.get('request_id'):
        remote = client.client.get_remote(state['request_id'])
    else:
        state = {'request': request, 'state': 'submission_uncertain'}
        atomic_json(state_path, state)
        remote = client.retrieve(DATASET, request)
        state['request_id'] = remote.request_id
        atomic_json(state_path, state)
    while True:
        state['state'] = remote.status
        atomic_json(state_path, state)
        if state['state'] == 'successful':
            break
        if state['state'] not in {'accepted', 'running'}:
            raise ValueError('Remote retrieval failed; inspect request ID')
        time.sleep(10)
    result = remote.get_results()
    if result.content_length > 100 * 1024 * 1024:
        raise ValueError('Monthly source exceeds expected 100 MiB cap')
    part = path.with_suffix('.zip.part')
    result.download(str(part))
    if not zipfile.is_zipfile(part):
        raise ValueError('Invalid ZIP source')
    part.replace(path)
    state.update(state='downloaded', file=fingerprint(path), retrieved_at=pd.Timestamp.now(tz='UTC').isoformat())
    atomic_json(state_path, state)


def plan():
    first, last = pd.Timestamp('2017-12-31'), pd.Timestamp('2025-12-30')
    return [(str(p), request_for(max(first, p.start_time), min(last, p.end_time.normalize())))
            for p in pd.period_range(first, last, freq='M')]


def run():
    output = OUT / 'cams_forecast_history.parquet'
    if output.exists():
        raise FileExistsError('Completed history exists')
    client = make_client()
    frames, reports = [], []
    jobs = plan()
    write_json(OUT / 'plan.json', {'jobs': [{'tag': tag, 'request': req} for tag, req in jobs],
        'nominal_release_not_measured': True, 'new_target_observations_read': False})
    for tag, request in jobs:
        source, converted = RAW / f'{tag}.zip', OUT / f'{tag}.parquet'
        write_json(OUT / 'progress.json', {'state': 'running', 'completed': len(reports), 'total': len(jobs), 'current': tag})
        if converted.exists():
            meta = json.loads(converted.with_suffix('.json').read_text(encoding='utf-8'))
            for name in ['source', 'output', 'code', 'boundary']:
                stamp = meta[name]
                from .common import ROOT
                if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
                    raise ValueError('Existing conversion lineage changed')
        else:
            fetch(request, source, client)
            meta = convert(source, request, converted)
        reports.append(meta); frames.append(pd.read_parquet(converted))
        print(f'CAMS {len(reports)}/{len(jobs)}: {tag}', flush=True)
    combined = pd.concat(frames, ignore_index=True).sort_values(['date', 'sgg_code'])
    validate_keys(combined)
    if len(combined) != 730500:
        raise ValueError('Incomplete 250-district 2018-2025 forecast history')
    write_frame(output, combined)
    write_json(output.with_suffix('.json'), {'partitions': reports, 'output': fingerprint(output),
        'rows': len(combined), 'historical_arrival_verified': False})
    write_json(OUT / 'progress.json', {'state': 'complete', 'completed': len(jobs), 'rows': len(combined)})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action', choices=['plan', 'run', 'pilot-check'])
    args = parser.parse_args()
    if args.action == 'plan':
        print(json.dumps({'months': len(plan()), 'first': plan()[0], 'last': plan()[-1]}))
    elif args.action == 'pilot-check':
        print(json.dumps(convert(DATA / 'raw/forecast_readiness_v1/cams_pilot.zip',
            request_for('2024-01-15', '2024-01-15'), OUT / 'pilot.parquet'), ensure_ascii=True))
    else:
        try:
            run()
        except Exception as exc:
            print(json.dumps({'state': 'stopped', 'error_type': type(exc).__name__,
                'http_status': getattr(getattr(exc, 'response', None), 'status_code', None)}), flush=True)
            raise SystemExit(1) from None
