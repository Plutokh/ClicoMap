"""File replacements must refresh displayed data without clearing other sessions."""
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from clicomap.dashboard import planning_data as data
from clicomap.utils import data_loader
from clicomap.utils.file_revision import file_revision


@pytest.fixture
def local_inputs(tmp_path, monkeypatch):
    monkeypatch.setenv('CLICOMAP_DATA_ROOT', str(tmp_path))
    (tmp_path / 'processed').mkdir()
    monkeypatch.setattr(data.inputs, 'read_geography', lambda path: pd.DataFrame({'sgg_code': ['11110']}))
    data._load_inputs.clear()
    data._load_geography.clear()
    yield tmp_path
    data._load_inputs.clear()
    data._load_geography.clear()


def test_input_cache_reuses_reads_and_refreshes_created_replaced_deleted_files(local_inputs, monkeypatch):
    path = local_inputs / 'processed' / 'capss_sector_yearly.parquet'
    read = pd.read_parquet
    calls = []

    def counted(*args, **kwargs):
        calls.append(args[0])
        return read(*args, **kwargs)

    monkeypatch.setattr(pd, 'read_parquet', counted)
    assert data.load_inputs()[1] is None
    pd.DataFrame({'nox_tpy': [100.]}).to_parquet(path)
    assert data.load_inputs()[1].nox_tpy.iloc[0] == 100.
    caller_copy = data.load_inputs()[1]
    caller_copy.loc[0, 'nox_tpy'] = -1  # Cached values are isolated from caller mutations.
    assert data.load_inputs()[1].nox_tpy.iloc[0] == 100.
    assert len(calls) == 1
    previous = path.stat().st_mtime_ns
    pd.DataFrame({'nox_tpy': [200.]}).to_parquet(path)
    os.utime(path, ns=(previous + 1_000_000_000, previous + 1_000_000_000))
    assert data.load_inputs()[1].nox_tpy.iloc[0] == 200.
    assert len(calls) == 2
    path.unlink()
    assert data.load_inputs()[1] is None


def test_policy_weather_loads_only_transport_columns(local_inputs):
    weather = pd.DataFrame({'sgg_code': ['11110'], 'date': [pd.Timestamp('2024-01-01')],
                            'u10_ms': [2.], 'v10_ms': [0.], 'raw_source_files': ['unused provenance']})
    weather.to_parquet(local_inputs / 'processed' / 'weather_sgg_daily.parquet')
    actual = data.load_inputs()[3]
    pd.testing.assert_frame_equal(actual, weather[['sgg_code', 'date', 'u10_ms', 'v10_ms']])


def test_geography_refreshes_on_file_revision(local_inputs, monkeypatch):
    path = local_inputs / 'static' / 'sgg.geojson'
    path.parent.mkdir()
    path.write_text('old', encoding='utf-8')
    monkeypatch.setattr(data.inputs, 'read_geography', lambda source: pd.DataFrame({'label': [path.read_text()]}))
    assert data.load_geography().label.iloc[0] == 'old'
    path.write_text('updated', encoding='utf-8')
    assert data.load_geography().label.iloc[0] == 'updated'


def test_curve_cache_refreshes_new_bundle(tmp_path, monkeypatch):
    monkeypatch.setenv('CLICOMAP_DATA_ROOT', str(tmp_path))
    path = tmp_path / 'processed' / 'lassocmaq_pilot_v2' / 'response_bundle.json'
    path.parent.mkdir(parents=True)
    calls = []

    def read_curve(path):
        calls.append(path)
        return json.loads(Path(path).read_text())

    monkeypatch.setattr(data.RegionalResponseCurve, 'load', read_curve)
    data._load_curve.clear()
    assert data.load_curve() is None
    path.write_text('{"bundle_id": "one"}', encoding='utf-8')
    assert data.load_curve() == data.load_curve() == {'bundle_id': 'one'}
    assert len(calls) == 1
    path.write_text('{"bundle_id": "updated"}', encoding='utf-8')
    assert data.load_curve() == {'bundle_id': 'updated'}
    assert len(calls) == 2
    data._load_curve.clear()


def test_annual_cache_tracks_boundary_and_reads_only_observations(tmp_path, monkeypatch):
    boundary = tmp_path / 'static' / 'sgg.geojson'
    boundary.parent.mkdir()
    boundary.write_text('first', encoding='utf-8')
    path = tmp_path / 'daily.parquet'
    pd.DataFrame({'sgg_code': ['11110'], 'date': [pd.Timestamp('2024-01-01')], 'pm25': [20.],
                  'source_file': ['unused metadata']}).to_parquet(path)
    monkeypatch.setattr(data_loader, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(data_loader, '_DAILY_OBSERVED', path)
    monkeypatch.setattr(data_loader, '_HISTORICAL_PARQUET', tmp_path / 'absent.parquet')
    monkeypatch.setattr(data_loader, 'load_sgg_geojson', lambda: pd.DataFrame({
        'sgg_code': ['11110'], 'sido_name': ['서울'], 'sgg_short_name': [boundary.read_text()]}))
    read = pd.read_parquet
    columns = []

    def counted(*args, **kwargs):
        columns.append(kwargs.get('columns'))
        return read(*args, **kwargs)

    monkeypatch.setattr(pd, 'read_parquet', counted)
    data_loader._load_pm25_historical.clear()
    before = data_loader.load_pm25_historical()
    assert before.sgg_name.iloc[0] == '서울 first'
    pd.testing.assert_frame_equal(before, data_loader.load_pm25_historical())
    assert columns == [['sgg_code', 'date', 'pm25']]
    boundary.write_text('replacement', encoding='utf-8')
    assert data_loader.load_pm25_historical().sgg_name.iloc[0] == '서울 replacement'
    assert len(columns) == 2
    assert file_revision(path)[0] == str(path)
    data_loader._load_pm25_historical.clear()
