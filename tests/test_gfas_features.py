"""Synthetic scientific contract tests, not evidence of real model accuracy."""
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from clicomap.pipeline import gfas_features as gf


def test_equal_area_grid_matches_independent_polygon_area():
    expected = gpd.GeoSeries([box(125,35,125.1,35.1)],crs=4326).to_crs(6933).area.iloc[0]
    assert gf.cell_areas([35.05],[125.05])[0,0] == pytest.approx(expected,rel=1e-10)


def test_missing_emission_invalidates_only_positive_weight_receptors():
    out = gf.weighted_mass(np.array([1.,np.nan]),np.array([[1.,1.],[2.,0.]]))
    assert np.isnan(out[0]) and out[1] == 2
    with pytest.raises(ValueError):
        gf.weighted_mass(np.array([-1.]),np.ones((1,1)))


def test_upwind_direction_calm_and_missing_wind():
    east = np.array([[10.,-10.]]*3)
    north = np.zeros_like(east)
    weight,valid = gf.directional_weight(east,north,np.abs(east),np.array([2.,0.,np.nan]),np.zeros(3))
    np.testing.assert_array_equal(weight[0],[1.,0.])
    np.testing.assert_array_equal(weight[1],[1.,1.])
    assert valid.tolist() == [True,True,False]


def test_zero_flux_is_zero_but_nan_flux_or_wind_is_not():
    geo = pd.DataFrame({'latitude':[35.05], 'longitude':[125.05]})
    flux = np.array([0.,np.nan,1e-8]).reshape(3,1,1)
    wind = np.array([0.,1.,np.nan]).reshape(3,1)
    values = gf.regional_proxies(flux,[35.05],[125.05],geo,wind,np.zeros_like(wind))
    np.testing.assert_array_equal(values[0,0],np.zeros(3))
    assert np.isnan(values[1]).all()
    assert values[2,0,0] > 0 and np.isnan(values[2,0,2])


def test_calendar_lag_and_unavailable_tail_remain_missing():
    keys = pd.DataFrame({'sgg_code':['11110']*4,'date':pd.date_range('2025-12-03',periods=4)})
    # Last available UTC source Dec 3 can first enter KST Dec 5, not Dec 3/4.
    available = pd.DataFrame({'sgg_code':['11110'],'date':[pd.Timestamp('2025-12-03')+pd.Timedelta(days=2)],
                              **{c:[7.] for c in gf.FEATURES},'gfas_source_present_lag2':[1]})
    out = gf.attach_features(keys,available)
    assert out.gfas_source_present_lag2.tolist() == [0,0,1,0]
    assert out.loc[[0,1,3],gf.FEATURES].isna().all().all()
    assert out.loc[2,gf.FEATURES].eq(7).all()
    with pytest.raises(ValueError,match='duplicate'):
        gf.attach_features(keys,pd.concat([available,available]))


def test_month_builder_uses_only_previous_target_day_wind(tmp_path, monkeypatch):
    import xarray as xr
    raw, csv, out = tmp_path/'raw', tmp_path/'csv', tmp_path/'out'
    for p in (raw,csv,out):
        p.mkdir()
    monkeypatch.setattr(gf.collector,'RAW',raw)
    monkeypatch.setattr(gf.collector,'OUT',csv)
    monkeypatch.setattr(gf,'OUT',out)
    monkeypatch.setattr(gf,'source_lineage',lambda *args:{'synthetic_test_only':True})
    monkeypatch.setattr(gf.collector,'regional_contract',lambda *args:None)
    tag = '2025-03-26_2025-03-26'
    ds = xr.Dataset({'pm2p5fire':(('valid_time','latitude','longitude'),np.array([[[1e-8,0.]]]))},
        coords={'valid_time':pd.to_datetime(['2025-03-27']),'latitude':[35.05],'longitude':[125.05,127.05]})
    ds.to_netcdf(raw/f'gfas_{tag}.nc')
    pd.DataFrame({'sgg_code':['11110'],'emission_date_utc':['2025-03-26'],'pm25_emission_kg_utc_day':[5.]}).to_csv(csv/f'gfas_{tag}_sgg_utc.csv',index=False)
    panel = pd.DataFrame({'sgg_code':['11110']*2,'date':pd.to_datetime(['2025-03-27','2025-03-28']),
                          'u10_ms':[2.,-2.],'v10_ms':[0.,0.]})
    regions = pd.DataFrame({'sgg_code':['11110'],'latitude':[35.05],'longitude':[126.05]})
    meta = gf.build_month(tag,gf.collector.request_for('2025-03-26','2025-03-26'),panel,regions,{}, {})
    frame = pd.read_parquet(out/f'{tag}.parquet')
    assert meta['target_start'] == '2025-03-28'
    assert frame.gfas_local_kg_lag2.iloc[0] == 5
    assert frame.gfas_upwind_weighted_kg_lag2.iloc[0] > 0  # eastward prior-day wind, not westward target-day wind
