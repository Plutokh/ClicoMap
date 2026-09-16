import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box
import xarray as xr

from clicomap.pipeline import cams_forecast as cf


def test_forecast_request_uses_prior_origin_and_next_kst_day_hours():
    req = cf.request_for('2024-01-15', '2024-01-15')
    assert req['time'] == ['00:00'] and req['type'] == ['forecast']
    times = pd.Timestamp('2024-01-15', tz='UTC') + pd.to_timedelta(np.array(req['leadtime_hour'], dtype=int), unit='h')
    local = times.tz_convert('Asia/Seoul')
    assert str(local[0]) == '2024-01-16 01:00:00+09:00'
    assert str(local[-1]) == '2024-01-17 00:00:00+09:00'
    with pytest.raises(ValueError):
        cf.request_for('2026-01-01', '2026-01-01')


def test_polygon_weights_do_not_assume_gfas_grid_size_or_fill_missing():
    geo = gpd.GeoDataFrame({'sgg_code': ['11110']}, geometry=[box(126.95, 36.95, 127.05, 37.05)], crs=4326)
    weights, coverage = cf.district_weights(geo, [37, 36.6], [127, 127.4])
    np.testing.assert_allclose(weights.toarray(), [[1, 0, 0, 0]])
    assert abs(coverage[0] - 1) < 1e-7
    with pytest.raises(ValueError, match='0.4'):
        cf.district_weights(geo, [37, 36.9], [127, 127.1])


def test_conversion_checks_units_origin_and_hourly_mean(tmp_path, monkeypatch):
    geo = gpd.GeoDataFrame({'sgg_code': ['11110']}, geometry=[box(126.95, 36.95, 127.05, 37.05)], crs=4326)
    monkeypatch.setattr(cf, 'boundaries', lambda: geo)
    origin = np.array(['2024-01-15'], dtype='datetime64[ns]')
    steps = np.arange(16, 40).astype('timedelta64[h]')
    ds = xr.Dataset({'pm2p5': (('forecast_reference_time', 'forecast_period', 'latitude', 'longitude'),
        np.broadcast_to(np.arange(1, 25)[None, :, None, None] * 1e-9, (1, 24, 2, 2)).copy())},
        coords={'forecast_reference_time': origin, 'forecast_period': steps,
                'latitude': [37., 36.6], 'longitude': [127., 127.4],
                'valid_time': (('forecast_reference_time', 'forecast_period'), origin[:, None] + steps[None, :])})
    ds.pm2p5.attrs.update(GRIB_dataType='fc', GRIB_paramId=210073, units='kg m**-3')
    nc = tmp_path / 'input.nc'
    ds.to_netcdf(nc)
    archive = tmp_path / 'input.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.write(nc, 'nested/data.nc')
    out = tmp_path / 'daily.parquet'
    cf.convert(archive, cf.request_for('2024-01-15', '2024-01-15'), out)
    row = pd.read_parquet(out).iloc[0]
    assert row.cams_pm25_forecast == pytest.approx(12.5)
    assert row.date == pd.Timestamp('2024-01-16')
    assert not row.historical_arrival_verified
    ds.pm2p5.attrs['GRIB_dataType'] = 'an'
    ds.to_netcdf(nc)
    with zipfile.ZipFile(archive, 'w') as z:
        z.write(nc, 'data.nc')
    with pytest.raises(ValueError, match='Wrong forecast type'):
        cf.convert(archive, cf.request_for('2024-01-15', '2024-01-15'), tmp_path / 'invalid.parquet')
