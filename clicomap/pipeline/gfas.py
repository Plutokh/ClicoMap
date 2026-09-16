"""Import the observed GFAS v1.2 NetCDF contract; never relabel UTC as KST.

No training, credential access, or canonical model-panel mutation occurs here.
Global input is retained and checked one day at a time to bound memory use.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from shapely.geometry import box
import xarray as xr

from .common import PROCESSED, boundaries, fingerprint, write_json

SOURCE = 'https://ads.atmosphere.copernicus.eu/datasets/cams-global-fire-emissions-gfas'
DOC = 'https://confluence.ecmwf.int/plugins/viewsource/viewpagesrc.action?pageId=514323238'
VARIABLES = {'pm2p5fire': (210087, 'kg m**-2 s**-1'),
             'apb': (210242, 'm'), 'apt': (210120, 'm'), 'mami': (210119, 'm')}
OUT = PROCESSED / 'gfas_v12'


def emission_dates(valid_time, start, end):
    """This importer only accepts the inspected end-of-UTC-day NetCDF convention."""
    dates = pd.date_range(start, end, freq='D')
    if not len(dates) or dates[0] < pd.Timestamp('2018-07-01') or dates[-1] > pd.Timestamp('2025-12-03'):
        raise ValueError('Four-variable GFAS v1.2 range must be 2018-07-01 through 2025-12-03')
    times = pd.DatetimeIndex(valid_time)
    if not times.equals(dates + pd.Timedelta(days=1)):
        raise ValueError('Unexpected GFAS period-end timestamps; do not guess an offset')
    return dates


def global_contract(ds, start, end):
    dates = emission_dates(ds.valid_time.values, start, end)
    if set(ds.data_vars) != set(VARIABLES):
        raise ValueError('Missing or unexpected GFAS variables')
    for axis, expected in [('latitude', 89.95 - np.arange(1800) * .1),
                           ('longitude', .05 + np.arange(3600) * .1)]:
        actual = ds[axis].values
        if actual.shape != expected.shape or not np.allclose(actual, expected, atol=1e-7, rtol=0):
            raise ValueError('Unexpected global native grid: ' + axis)
    for name, (param, unit) in VARIABLES.items():
        arr = ds[name]
        if (arr.dims != ('valid_time', 'latitude', 'longitude')
                or arr.attrs.get('GRIB_paramId') != param
                or arr.attrs.get('units') != unit
                or arr.attrs.get('GRIB_stepType') != 'avg'):
            raise ValueError('Unexpected variable contract: ' + name)
    return dates


def polygon_weights(geo, lat, lon):
    """Equal-area native-cell intersections; no nearest-centroid substitution."""
    cells = gpd.GeoDataFrame(geometry=[box(x-.05, y-.05, x+.05, y+.05)
                                      for y in lat for x in lon], crs=4326).to_crs(6933)
    polygons = geo.to_crs(6933)
    rows, cols, values, coverage = [], [], [], []
    for i, shape in enumerate(polygons.geometry):
        ids = cells.sindex.query(shape, predicate='intersects')
        areas = cells.geometry.iloc[ids].intersection(shape).area.to_numpy()
        positive = areas > 0
        ids, areas = ids[positive], areas[positive]
        fraction = float(areas.sum() / shape.area)
        if not .99999 <= fraction <= 1.00001:
            raise ValueError('GFAS grid does not fully cover a district')
        rows.extend([i] * len(ids))
        cols.extend(ids)
        values.extend(areas / areas.sum())
        coverage.append(fraction)
    return (csr_matrix((values, (rows, cols)), shape=(len(geo), len(cells))),
            polygons.area.to_numpy(), coverage)


def aggregate_flux(values, weights, areas):
    """Missing contributors invalidate the region; zero is retained as an estimate."""
    flat = np.asarray(values, dtype=float).reshape(-1)
    if np.isinf(flat).any() or (flat[np.isfinite(flat)] < 0).any():
        raise ValueError('Invalid GFAS PM2.5 flux')
    valid = (weights @ (~np.isfinite(flat)).astype(float)) == 0
    mean = np.asarray(weights @ np.nan_to_num(flat, nan=0.))
    mean[~valid] = np.nan
    return mean, mean * areas * 86400.


def convert(path, start, end, request_id, output=OUT):
    path, output = Path(path), Path(output)
    tag = f'{start}_{end}'
    outputs = [output / f'gfas_{tag}_east_asia.nc',
               output / f'gfas_{tag}_sgg_utc.csv', output / f'gfas_{tag}_quality.json']
    if any(p.exists() for p in outputs):
        raise FileExistsError('Output exists; preserve the existing import and inspect before rerunning')
    source = fingerprint(path)
    geo = boundaries()
    global_stats = {v: dict(missing=0, negative=0, positive=0, infinite=0) for v in VARIABLES}
    with xr.open_dataset(path) as ds:
        dates = global_contract(ds, start, end)
        # Read one global variable/day, not the entire multi-GB uncompressed cube.
        for t in range(len(dates)):
            for name in VARIABLES:
                a = ds[name].isel(valid_time=t).values
                stats = global_stats[name]
                stats['missing'] += int(np.isnan(a).sum())
                stats['negative'] += int((a < 0).sum())
                stats['positive'] += int((a > 0).sum())
                stats['infinite'] += int(np.isinf(a).sum())
        if any(s['negative'] or s['infinite'] for s in global_stats.values()):
            raise ValueError('Invalid raw values; retained input requires review')
        region = ds.sel(latitude=slice(45,25), longitude=slice(110,135)).load()
        local = region.sel(latitude=slice(39,32), longitude=slice(124,132))
        weights, areas, coverage = polygon_weights(geo, local.latitude.values, local.longitude.values)
        frames = []
        for t, day in enumerate(dates):
            mean, mass = aggregate_flux(local.pm2p5fire.isel(valid_time=t).values, weights, areas)
            frames.append(pd.DataFrame({
                'sgg_code': geo.sgg_code.to_numpy(), 'emission_date_utc': day.strftime('%Y-%m-%d'),
                'period_end_utc': (day+pd.Timedelta(days=1)).strftime('%Y-%m-%dT00:00:00Z'),
                'earliest_kst_midnight_target_date': (day+pd.Timedelta(days=2)).strftime('%Y-%m-%d'),
                'pm25_flux_kg_m2_s': mean, 'pm25_emission_kg_utc_day': mass,
                'complete_spatial_coverage': np.isfinite(mean),
            }))
        frame = pd.concat(frames, ignore_index=True)
        if frame.duplicated(['sgg_code','emission_date_utc']).any():
            raise ValueError('Duplicate district/day keys')
        active = region.pm2p5fire.values > 0
        heights = {v: int((active & (region[v].values == 0)).sum()) for v in ['apb','apt','mami']}
        metadata = {v: {'units': str(ds[v].attrs['units']),
                        'long_name': str(ds[v].attrs['long_name']),
                        'param_id': int(ds[v].attrs['GRIB_paramId'])} for v in VARIABLES}
        region.attrs.update(source=SOURCE, gfas_version='1.2',
                            time_semantics='valid_time is UTC daily averaging period END; not KST day',
                            height_datum_status='unresolved: legacy docs ASL versus current ecCodes above surface')
        output.mkdir(parents=True, exist_ok=True)
        region.to_netcdf(outputs[0], engine='netcdf4',
                         encoding={v: {'zlib':True, 'complevel':4} for v in VARIABLES})
        frame.to_csv(outputs[1], index=False, encoding='utf-8-sig')
    quality = {
        'source': source, 'source_page': SOURCE, 'request_id': request_id,
        'inspected_at': pd.Timestamp.now(tz='UTC').isoformat(),
        'source_retrieved_at': None, 'retrieval_note': 'Chrome download; exact transfer timestamp not recorded',
        'request': {'start':start, 'end':end, 'area':'global', 'data_format':'netcdf'},
        'global_value_checks': global_stats, 'east_asia_bbox_wsen':[110,25,135,45],
        'days':len(dates), 'districts':len(geo), 'district_rows':len(frame),
        'district_flux_missing_rows':int(frame.pm25_flux_kg_m2_s.isna().sum()),
        'min_polygon_coverage': min(coverage), 'max_polygon_coverage':max(coverage),
        'grid_resolution_degrees':.1, 'netcdf_period_end_offset_days':1,
        'variables':metadata, 'positive_flux_zero_height_cells_east_asia':heights,
        'height_datum_verified':False, 'height_used_in_model':False,
        'model_updated':False, 'independent_validation_performed':False,
        'code': fingerprint(__file__), 'boundary':fingerprint(PROCESSED.parent/'static/sgg.geojson'),
        'outputs': [fingerprint(p) for p in outputs[:2]],
        'caveats':[
            'GFAS emissions are satellite-constrained estimates, not measured surface PM concentrations.',
            'UTC daily totals are not KST daily totals. No fractional temporal redistribution was performed.',
            'Earliest KST midnight target uses nominal next-day 07 UTC availability, not archived actual release timestamps; not operational approval.',
            'A zero emission estimate is not proof of no wildfire; height zero at positive flux is not treated as verified zero-height smoke.',
            'Height datum conflict retained; no subtraction from ERA5 boundary-layer height or causal policy conversion.',
            'Already-inspected 2025 and 2026 Jan-Feb outcomes cannot become a new independent holdout.',
        ],
        'documentation':[DOC],
        'attribution':'Contains modified Copernicus Atmosphere Monitoring Service Information 2025. Neither the European Commission nor ECMWF is responsible for its use.',
    }
    write_json(outputs[2], quality)
    write_json(path.with_suffix('.source.json'), {
        **source, 'source_page':SOURCE, 'request_id':request_id,
        'request':quality['request'], 'variables':metadata,
        'inspected_at':quality['inspected_at'], 'retrieved_at':None,
        'credentials_stored':False,
    })
    print({'days':len(dates),'district_rows':len(frame),'quality':str(outputs[2])}, flush=True)
    return quality


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--input', required=True)
    parser.add_argument('--start', required=True)
    parser.add_argument('--end', required=True)
    parser.add_argument('--request-id', required=True)
    args = parser.parse_args()
    convert(args.input, args.start, args.end, args.request_id)


if __name__ == '__main__':
    main()
