"""Recompute archived forecasts using dense intersections and time-first averaging."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box
import xarray as xr

from clicomap.pipeline import cams_forecast as cf
from clicomap.pipeline.common import ROOT, boundaries, fingerprint, validate_keys, write_json


def check(partial=False):
    history = cf.OUT / 'cams_forecast_history.parquet'
    if partial:
        jobs = json.loads((cf.OUT / 'annual_plan.json').read_text(encoding='utf-8'))['jobs']
        parts = [cf.OUT / (j['tag'] + '.json') for j in jobs]
        meta = {'partitions': [json.loads(p.read_text(encoding='utf-8')) for p in parts if p.exists()]}
    else:
        meta = json.loads(history.with_suffix('.json').read_text(encoding='utf-8'))
    geo = boundaries().to_crs(6933)
    checked, frames = [], []
    weights, grid = None, None
    for part in meta['partitions']:
        for name in ['source', 'output', 'code', 'boundary']:
            stamp = part[name]
            assert fingerprint(ROOT / stamp['source_file'])['sha256'] == stamp['sha256']
        frame = pd.read_parquet(ROOT / part['output']['source_file'])
        with zipfile.ZipFile(ROOT / part['source']['source_file']) as z, tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'source.nc'
            source.write_bytes(z.read([n for n in z.namelist() if n.endswith('.nc')][0]))
            with xr.open_dataset(source) as ds:
                current = (tuple(ds.latitude.values), tuple(ds.longitude.values))
                if current != grid:
                    grid = current
                    cells = gpd.GeoSeries([box(x-.2, y-.2, x+.2, y+.2) for y in current[0] for x in current[1]], crs=4326).to_crs(6933)
                    # Dense all-cell intersections, no production spatial index/sparse multiplication.
                    weights = np.array([cells.intersection(p).area.to_numpy() for p in geo.geometry])
                    np.testing.assert_allclose(weights.sum(axis=1), geo.area.to_numpy(), rtol=1e-8)
                    weights /= weights.sum(axis=1, keepdims=True)
                values = ds.pm2p5.transpose('forecast_reference_time','forecast_period','latitude','longitude').values.astype(np.float64)
                assert np.isfinite(values).all() and (values >= 0).all()
                daily_grid = values.mean(axis=1).reshape(len(values), -1) * 1e9
                district = daily_grid @ weights.T
                np.testing.assert_allclose(district.reshape(-1), frame.cams_pm25_forecast.to_numpy(), rtol=0, atol=1e-9)
                expected_dates = pd.DatetimeIndex(ds.forecast_reference_time.values) + pd.Timedelta(days=1)
                np.testing.assert_array_equal(np.repeat(expected_dates.values, len(geo)), frame.date.to_numpy())
                assert len(ds.forecast_period) == 24
                # Target-date KST hour labels 01..24; final timestamp is next midnight.
                kst = ds.valid_time.transpose('forecast_reference_time','forecast_period').values + np.timedelta64(9,'h')
                np.testing.assert_array_equal(kst[:,0], expected_dates.values + np.timedelta64(1,'h'))
                np.testing.assert_array_equal(kst[:,-1], expected_dates.values + np.timedelta64(24,'h'))
        frames.append(frame)
        checked.append({'source': part['source']['source_file'], 'rows': len(frame), 'dense_time_first_recalculation': True})
    combined = pd.concat(frames, ignore_index=True).sort_values(['date','sgg_code']).reset_index(drop=True)
    saved = combined if partial else pd.read_parquet(history)
    pd.testing.assert_frame_equal(combined, saved)
    validate_keys(saved)
    assert saved.sgg_code.nunique() == 250
    assert not saved.historical_arrival_verified.any()
    if not partial:
        assert len(saved) == 730500
        assert fingerprint(history)['sha256'] == meta['output']['sha256']
    filename = 'partial_independent_check.json' if partial else 'independent_collection_check.json'
    write_json(cf.OUT / filename, {'rows':len(saved), 'partitions':checked,
        'complete_history': not partial,
        'all_rows_recomputed': True, 'date_and_24_hour_mapping_verified': True,
        'historical_arrival_verified':False, 'source':None if partial else fingerprint(history), 'checker':fingerprint(__file__)})
    print(json.dumps({'rows':len(saved), 'partitions':len(checked), 'complete_history':not partial, 'passed':True}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--partial', action='store_true')
    check(parser.parse_args().partial)
