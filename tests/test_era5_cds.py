"""Synthetic weather is confined to tests; no synthetic production fill values."""
import json
from types import SimpleNamespace
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from scipy.sparse import csr_matrix
from shapely.geometry import box

pytest.importorskip('netCDF4')
from netCDF4 import Dataset

from clicomap.pipeline import era5_cds as era, era5_collect as collect, inputs
from clicomap.pipeline.common import WEATHER_COLUMNS


def regions():
    return gpd.GeoDataFrame({'sgg_code': ['11110', '11140'], 'sgg_name': ['A', 'B']},
                            geometry=[box(124, 35, 124.125, 35.125),
                                      box(124.125, 35, 124.375, 35.125)], crs=4326)


def fixture_hourly(times):
    defaults = {'t2m': 283.15, 'd2m': 278.15, 'sp': 100000., 'u10': 3., 'v10': 4., 'blh': 500., 'tp': .001}
    return era.Hourly(times, np.array([35., 35.25]), np.array([124., 124.25]),
                      {key: np.full((len(times), 2, 2), value) for key, value in defaults.items()})


def simple_weights():
    return csr_matrix([[1., 0., 0., 0.], [0., 1., 0., 0.]])


def test_request_plan_leap_year_and_initial_padding():
    jobs = collect.collection_jobs('2018-01', '2025-12')
    assert len(jobs) == 97
    assert jobs[0]['request']['year'] == ['2017']
    assert jobs[0]['request']['day'] == ['31']
    assert jobs[0]['request']['time'] == [f'{h:02d}:00' for h in range(16, 24)]
    assert len(collect.collection_jobs('2024-02', '2024-02')[1]['request']['day']) == 29
    assert len(collect.collection_jobs('2023-02', '2023-02')[1]['request']['day']) == 28
    assert sum(era.expected_times(m).size for m in era.month_periods('2018-01', '2025-12')) == 2922*24
    with pytest.raises(ValueError):
        collect.collection_jobs('2025-01', '2018-01')


def test_kst_hour_ending_includes_midnight_and_excludes_next_day():
    times = era.expected_times(pd.Period('2024-01'))
    assert times[0] == pd.Timestamp('2023-12-31 16:00')
    assert times[23] == pd.Timestamp('2024-01-01 15:00')
    assert times[-1] == pd.Timestamp('2024-01-31 15:00')
    data = fixture_hourly(times)
    data.values['t2m'][:24] = 273.15
    data.values['t2m'][24:] = 297.15
    frame = era.daily_frame(pd.Period('2024-01'), data, regions(), simple_weights())
    assert len(frame) == 31*2
    assert frame.loc[frame.date.eq('2024-01-01'), 'temperature_2m_c'].tolist() == [0., 0.]
    assert frame.loc[frame.date.eq('2024-01-02'), 'temperature_2m_c'].tolist() == pytest.approx([24., 24.])
    assert frame.precipitation_mm.tolist() == pytest.approx([24.]*62)
    assert frame.surface_pressure_hpa.eq(1000).all()
    assert frame.wind_speed_mean_ms.eq(5).all()
    assert frame.hour_count.eq(24).all() and frame.valid_hours.eq(24).all()


def test_missing_padding_never_becomes_valid_day():
    month = pd.Period('2024-01')
    data = fixture_hourly(pd.date_range('2024-01-01', '2024-01-31 23:00', freq='h'))
    frame = era.daily_frame(month, data, regions(), simple_weights())
    assert frame.hour_count.iloc[0] == 16 and frame.valid_hours.iloc[0] == 16
    assert frame.loc[frame.date.eq('2024-01-01'), WEATHER_COLUMNS].isna().all().all()
    assert frame.loc[frame.date.eq('2024-01-31'), 'quality_flag'].eq('reanalysis').all()


@pytest.mark.parametrize('bad_value', [np.nan, np.inf, -1.])
def test_bad_precipitation_invalidates_only_intersecting_region(bad_value):
    month = pd.Period('2024-02')
    data = fixture_hourly(era.expected_times(month))
    data.values['tp'][0, 0, 0] = bad_value
    frame = era.daily_frame(month, data, regions(), simple_weights())
    assert frame.valid_hours.iloc[0] == 23
    assert frame.loc[0, WEATHER_COLUMNS].isna().all()
    assert frame.quality_flag.iloc[1] == 'reanalysis'
    assert frame.quality_flag.ne('reanalysis').sum() == 1
    assert frame.date.max() == '2024-02-29'


def test_wind_speed_is_mean_of_hourly_magnitudes():
    month = pd.Period('2024-01')
    data = fixture_hourly(era.expected_times(month))
    data.values['u10'][::2] = -3.
    data.values['v10'][::2] = -4.
    frame = era.daily_frame(month, data, regions(), simple_weights())
    assert frame.u10_ms.eq(0).all() and frame.v10_ms.eq(0).all()
    assert frame.wind_speed_mean_ms.eq(5).all()


def test_exact_cell_overlap_and_outside_grid_rejection():
    geo = regions()
    geo.loc[0, 'geometry'] = box(124.0625, 35, 124.3125, 35.1)
    weights, coverage = era.area_weights(geo, [35., 35.25], [124., 124.25])
    assert weights.toarray()[0].tolist() == pytest.approx([.25, .75, 0., 0.])
    assert coverage == pytest.approx([1., 1.])
    assert np.asarray(weights.sum(axis=1)).ravel().tolist() == pytest.approx([1., 1.])
    geo.loc[0, 'geometry'] = box(120, 35, 121, 36)
    with pytest.raises(ValueError, match='fully cover'):
        era.area_weights(geo, [35., 35.25], [124., 124.25])


def test_conflicting_time_or_grid_rejected():
    first = fixture_hourly(pd.date_range('2024-01-01', periods=2, freq='h'))
    with pytest.raises(ValueError, match='Duplicate timestamps'):
        era.combine_hourly([first, first])
    second = fixture_hourly(pd.date_range('2024-01-02', periods=2, freq='h'))
    second.lon += .25
    with pytest.raises(ValueError, match='Spatial grid'):
        era.combine_hourly([first, second])


def make_archive(tmp_path, wrong_units=False, duplicate=False):
    nc_path = tmp_path / 'fixture.nc'
    with Dataset(nc_path, 'w') as nc:
        for name, size in [('valid_time', 2), ('latitude', 2), ('longitude', 2)]:
            nc.createDimension(name, size)
        time = nc.createVariable('valid_time', 'i8', ('valid_time',))
        time.units = 'hours since 2024-01-01'
        time[:] = [0, 0] if duplicate else [1, 0]  # exercise sorting
        nc.createVariable('latitude', 'f8', ('latitude',))[:] = [35.25, 35.]
        nc.createVariable('longitude', 'f8', ('longitude',))[:] = [124.25, 124.]
        for short, (_, units, *_rest) in era.VARIABLES.items():
            var = nc.createVariable(short, 'f8', ('valid_time', 'latitude', 'longitude'))
            var.units = 'wrong' if wrong_units and short == 'tp' else units
            var[:] = np.arange(8).reshape(2, 2, 2)
    path = tmp_path / 'fixture.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.write(nc_path, 'data_stream-oper.nc')
    return path


def test_netcdf_archive_sorting_and_unit_validation(tmp_path):
    data = era.read_archive(make_archive(tmp_path))
    assert data.times[0] == pd.Timestamp('2024-01-01')
    assert data.lat.tolist() == [35., 35.25]
    assert data.lon.tolist() == [124., 124.25]
    assert data.values['t2m'][0, 0, 0] == 7.
    with pytest.raises(ValueError, match='units'):
        era.read_archive(make_archive(tmp_path, wrong_units=True))
    with pytest.raises(ValueError, match='duplicate'):
        era.read_archive(make_archive(tmp_path, duplicate=True))


def test_fetch_resumes_same_remote_id_and_reuses_existing_archive(tmp_path, monkeypatch):
    job = collect.collection_jobs('2024-01', '2024-01', tmp_path)[0]
    counters = {'submitted': 0, 'resumed': 0, 'downloaded': 0}
    class Remote:
        request_id = 'test-remote-id'
        def download(self, target):
            counters['downloaded'] += 1
            if counters['downloaded'] == 1:
                raise ConnectionError('synthetic interrupted download')
            from pathlib import Path
            Path(target).write_bytes(b'test-only')
    class Client:
        def __init__(self):
            self.client = self
        def retrieve(self, dataset, request):
            counters['submitted'] += 1
            return Remote()
        def get_remote(self, request_id):
            assert request_id == 'test-remote-id'
            counters['resumed'] += 1
            return Remote()
    monkeypatch.setattr(collect, 'verify_archive', lambda path, request: collect.fingerprint(path))
    client = Client()
    with pytest.raises(ConnectionError):
        collect.fetch_job(job, client)
    collect.fetch_job(job, client)
    collect.fetch_job(job, client)
    assert counters == {'submitted': 1, 'resumed': 1, 'downloaded': 2}
    saved = json.loads(job['path'].with_suffix('.collection.json').read_text())
    assert saved['state'] == 'verified' and saved['request_id'] == 'test-remote-id'
    job['path'].write_bytes(b'changed-test-file')
    with pytest.raises(ValueError, match='hash changed'):
        collect.fetch_job(job, client)


def test_uncertain_submission_is_not_resubmitted(tmp_path):
    job = collect.collection_jobs('2024-01', '2024-01', tmp_path)[0]
    collect.atomic_json(job['path'].with_suffix('.collection.json'),
                        {'dataset': collect.DATASET, 'request': job['request'], 'state': 'submission_uncertain'})
    with pytest.raises(RuntimeError, match='interrupted before ID'):
        collect.fetch_job(job, SimpleNamespace())


def test_cds_provenance_survives_weather_ingestion(tmp_path, monkeypatch):
    month = pd.Period('2024-01')
    data = fixture_hourly(era.expected_times(month))
    frame = era.daily_frame(month, data, regions(), simple_weights())
    path = tmp_path / 'daily.csv'
    frame.to_csv(path, index=False)
    monkeypatch.setattr(inputs, 'boundaries', regions)
    monkeypatch.setattr(inputs, 'PROCESSED', tmp_path)
    inputs.ingest_weather([path])
    result = pd.read_parquet(tmp_path / 'weather_sgg_daily.parquet')
    assert result.source.eq(era.SOURCE).all()
    frame['source'] = 'unverified'
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match='Unknown or mixed'):
        inputs.ingest_weather([path])


def test_conversion_preflight_missing_months_and_padding(tmp_path):
    with pytest.raises(ValueError, match='monthly archives'):
        era.convert('2024-01', '2024-01', tmp_path, tmp_path / 'out')
    era.month_path(tmp_path, pd.Period('2024-01')).write_bytes(b'unread-test-placeholder')
    with pytest.raises(ValueError, match='leading UTC padding'):
        era.convert('2024-01', '2024-01', tmp_path, tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


def test_bounded_collector_completes_then_converts(tmp_path, monkeypatch):
    import threading
    calls, guard = [], threading.Lock()
    barrier = threading.Barrier(2, timeout=10)
    def fake_fetch(job, client):
        with guard:
            index = len(calls)
            calls.append(job['path'].name)
        if index < 2:
            barrier.wait()
        return {'sha256': 'synthetic-test-hash'}
    monkeypatch.setattr(collect, 'make_client', lambda: object())
    monkeypatch.setattr(collect, 'fetch_job', fake_fetch)
    def fake_convert(start, end, raw, output):
        assert len(calls) == 3
        assert start == '2024-01' and end == '2024-02'
        return {'output': {'source_file': 'synthetic-test-only.csv'}, 'valid_rows': 60*2}
    monkeypatch.setattr(collect, 'convert', fake_convert)
    collect.collect('2024-01', '2024-02', tmp_path, tmp_path / 'out', workers=2)
    saved = json.loads((tmp_path / 'collection_2024-01_2024-02.json').read_text())
    assert saved['state'] == 'complete' and len(saved['completed']) == 3
    assert not (tmp_path / 'collection.lock').exists()


def test_collector_failure_preserves_state_and_prevents_conversion(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(collect, 'make_client', lambda: object())
    def failed_fetch(job, client):
        calls.append(job)
        raise ConnectionError('test-only secret should not be serialized')
    monkeypatch.setattr(collect, 'fetch_job', failed_fetch)
    monkeypatch.setattr(collect, 'convert', lambda *args: pytest.fail('Must not convert failed collection'))
    with pytest.raises(ConnectionError):
        collect.collect('2024-01', '2024-02', tmp_path, tmp_path / 'out', workers=1)
    saved_text = (tmp_path / 'collection_2024-01_2024-02.json').read_text()
    saved = json.loads(saved_text)
    assert len(calls) == 1 and saved['state'] == 'stopped'
    assert saved['error_type'] == 'ConnectionError'
    assert 'secret' not in saved_text
    assert not (tmp_path / 'collection.lock').exists()
