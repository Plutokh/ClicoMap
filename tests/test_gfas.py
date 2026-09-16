"""Synthetic fixtures only: UTC convention, coverage and missing-value guardrails."""
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from scipy.sparse import csr_matrix
from shapely.geometry import box

from clicomap.pipeline.gfas import emission_dates, aggregate_flux, polygon_weights
from clicomap.pipeline import gfas_collect as collector


def test_period_end_is_not_emission_day_or_kst_day():
    days = emission_dates(pd.date_range('2025-03-02','2025-04-01'), '2025-03-01','2025-03-31')
    assert days[0] == pd.Timestamp('2025-03-01')
    assert days[-1] == pd.Timestamp('2025-03-31')
    with pytest.raises(ValueError, match='timestamps'):
        emission_dates(pd.date_range('2025-03-01','2025-03-31'), '2025-03-01','2025-03-31')
    with pytest.raises(ValueError, match='range'):
        emission_dates(['2026-01-02'],'2026-01-01','2026-01-01')


def test_flux_units_missing_not_zero_and_negative_rejected():
    weights = csr_matrix([[.25,.75],[1.,0.]])
    mean, mass = aggregate_flux([1e-8,3e-8], weights, np.array([100.,200.]))
    np.testing.assert_allclose(mean,[2.5e-8,1e-8])
    np.testing.assert_allclose(mass,[.216,.1728])
    mean, mass = aggregate_flux([0.,np.nan],weights,np.array([100.,200.]))
    assert np.isnan(mean[0]) and np.isnan(mass[0]) and mean[1] == mass[1] == 0
    with pytest.raises(ValueError):
        aggregate_flux([0.,-1.],weights,np.array([100.,200.]))


def test_polygon_intersections_not_centroid_and_outside_rejected():
    geo = gpd.GeoDataFrame({'sgg_code':['11110']},geometry=[box(124,35,124.2,35.1)],crs=4326)
    weights, areas, coverage = polygon_weights(geo, np.array([35.05]),np.array([124.05,124.15]))
    np.testing.assert_allclose(weights.toarray(),[[.5,.5]],atol=1e-8)
    assert areas[0] > 0 and coverage[0] == pytest.approx(1.)
    with pytest.raises(ValueError,match='fully cover'):
        polygon_weights(geo,np.array([35.05]),np.array([124.05]))


def test_regional_collection_dates_and_variable_availability():
    plan = collector.jobs()
    assert len(plan) == 96
    assert plan[-1][1]['date'] == ['2025-12-01/2025-12-03']
    assert 'altitude_of_plume_bottom' not in plan[0][1]['variable']
    assert 'altitude_of_plume_bottom' in plan[6][1]['variable']
    assert plan[0][1]['area'] == [45,110,25,135]
    with pytest.raises(ValueError):
        collector.request_for('2018-06-30','2018-07-01')
    with pytest.raises(ValueError):
        collector.jobs('2025-12-01','2026-01-01')


def test_regional_contract_rejects_shifted_grid_units_dates_and_negative():
    import xarray as xr
    request = collector.request_for('2025-03-26','2025-03-26')
    ds = xr.Dataset(coords={'valid_time':pd.to_datetime(['2025-03-27']),
        'latitude':44.95-np.arange(200)*.1,'longitude':110.05+np.arange(250)*.1})
    for name,(param,unit) in collector.VARIABLES.items():
        ds[name] = (('valid_time','latitude','longitude'),np.zeros((1,200,250),dtype='float32'))
        ds[name].attrs.update(GRIB_paramId=param,units=unit,GRIB_stepType='avg')
    assert len(collector.regional_contract(ds,request)[0]) == 1
    # Missing optional height must not masquerade as measured zero, while the
    # emission field and the two base height fields remain strictly required.
    assert 'apb' not in collector.regional_contract(ds.drop_vars('apb'),request)[1]
    for required in ('pm2p5fire','mami','apt'):
        with pytest.raises(ValueError,match='variables'):
            collector.regional_contract(ds.drop_vars(required),request)
    with pytest.raises(ValueError,match='coordinates'):
        collector.regional_contract(ds.assign_coords(longitude=ds.longitude+.05),request)
    with pytest.raises(ValueError,match='date'):
        collector.regional_contract(ds.assign_coords(valid_time=pd.to_datetime(['2025-03-26'])),request)
    ds.pm2p5fire.attrs['units'] = 'ug m-3'
    with pytest.raises(ValueError,match='metadata'):
        collector.regional_contract(ds,request)
    ds.pm2p5fire.attrs['units'] = collector.VARIABLES['pm2p5fire'][1]
    ds.pm2p5fire.values[0,0,0] = -1
    with pytest.raises(ValueError,match='values'):
        collector.regional_contract(ds,request)


def test_existing_job_id_is_reused_without_submission(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    monkeypatch.setattr(collector,'RAW',tmp_path)
    request = collector.request_for('2025-03-26','2025-03-26')
    tag = '2025-03-26_2025-03-26'
    (tmp_path/f'gfas_{tag}.collection.json').write_text(json.dumps({
        'dataset':collector.DATASET,'request':request,'state':'failed','request_id':'test-id'},
        ensure_ascii=False),encoding='utf-8')
    remote = SimpleNamespace(status='failed')
    calls = []
    client = SimpleNamespace(client=SimpleNamespace(get_remote=lambda job:(calls.append(job) or remote)))
    with pytest.raises(RuntimeError):
        collector.fetch(tag,request,client)
    assert calls == ['test-id']


def test_successful_download_records_hash_and_reuses_utf8_state(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    monkeypatch.setattr(collector,'RAW',tmp_path)
    request = collector.request_for('2025-03-26','2025-03-26')
    tag = '2025-03-26_2025-03-26'
    def checked(path, request):
        return collector.fingerprint(path)
    monkeypatch.setattr(collector,'verify',checked)
    result = SimpleNamespace(content_length=1,download=lambda path:__import__('pathlib').Path(path).write_bytes(b'0'))
    remote = SimpleNamespace(request_id='test-id',status='successful',get_results=lambda:result)
    client = SimpleNamespace(retrieve=lambda dataset,req:remote)
    state = collector.fetch(tag,request,client)
    assert state['state'] == 'verified' and state['source_file'].endswith('.nc')
    assert json.loads((tmp_path/f'gfas_{tag}.collection.json').read_text(encoding='utf-8'))['request'] == request
    assert collector.fetch(tag,request,None)['sha256'] == state['sha256']


def test_complete_partial_transfer_is_verified_without_redownload(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    monkeypatch.setattr(collector,'RAW',tmp_path)
    monkeypatch.setattr(collector,'verify',lambda p,r:collector.fingerprint(p))
    tag = '2018-07-01_2018-07-31'
    request = collector.request_for('2018-07-01','2018-07-31')
    (tmp_path/f'gfas_{tag}.nc.part').write_bytes(b'complete')
    (tmp_path/f'gfas_{tag}.collection.json').write_text(json.dumps({
        'dataset':collector.DATASET,'request':request,'request_id':'saved','state':'successful'}),encoding='utf-8')
    def forbidden(*args):
        pytest.fail('Already complete transfer must not be downloaded or submitted again')
    result = SimpleNamespace(content_length=8,download=forbidden)
    remote = SimpleNamespace(status='successful',get_results=lambda:result)
    client = SimpleNamespace(client=SimpleNamespace(get_remote=lambda job:remote),retrieve=forbidden)
    state = collector.fetch(tag,request,client)
    assert state['reused_complete_transfer'] and state['retrieved_at'] is None
    assert state['verified_at'] and (tmp_path/f'gfas_{tag}.nc').read_bytes() == b'complete'
