from dataclasses import replace
import json

import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline.common import RegionMapper, validate_keys, station_address_key
from clicomap.pipeline.observations import normalize_pm
from clicomap.pipeline.spatial import weight_matrix
from clicomap.pipeline.inputs import validate_policies, ingest_weather
from clicomap.pipeline.model import ForecastBaseline, two_way_fit, event_design
from clicomap.scenarios.regional import PolicyScenario, simulate_regional, vehicle_share


def edges():
    return pd.DataFrame({'source_sgg': ['11110', '11110', '11140', '11140', '11170', '11170'],
                         'receptor_sgg': ['11140', '11170', '11110', '11170', '11110', '11140'],
                         'distance_km': [10, 10, 10, 20, 10, 20],
                         'bearing_deg': [90, -90, -90, -90, 90, 90], 'adjacent': [False]*6})


def test_spatial_direction_and_conservation():
    codes = ['11110', '11140', '11170']
    w, q = weight_matrix(edges(), codes, pd.DataFrame({'sgg_code': codes, 'u10_ms': [2]*3, 'v10_ms': [0]*3}))
    assert w[0, 1] == 1 and w[0, 2] == 0  # eastward motion must go east
    assert np.allclose(w.sum(axis=1), 1)
    assert np.diag(w).sum() == 0
    assert (w.T @ np.array([-10, 0, 0]))[1] == -10
    calm, flags = weight_matrix(edges(), codes)
    assert flags.weather_fallback.all()
    assert calm[0, 1] == calm[0, 2]
    isolated, flags = weight_matrix(edges(), codes, max_km=1)
    assert np.isfinite(isolated).all() and isolated.sum() == 0 and flags.isolated.all()


def test_boundary_names_and_ambiguous_city():
    m = RegionMapper()
    assert m.resolve('경기 수원시', '경기도 수원시 팔달구 효원로 1') == '41115'
    assert m.resolve('경기 수원시') is None  # must not allocate to an arbitrary district
    assert m.resolve('충북 충주시') == '43130'
    assert m.resolve('경남 고성군') != m.resolve('강원 고성군')
    assert m.resolve('대구 군위군') == m.resolve('경북 군위군')


def pm_rows():
    return pd.DataFrame({'지역': ['서울 종로구']*48, '망': ['도시대기']*48,
                         '측정소코드': ['a']*24 + ['b']*24,
                         '측정일시': [f'20240229{h:02d}' for h in range(1, 25)]*2,
                         'PM25': [10]*24 + [30]*24, '주소': ['서울 종로구 도로 1']*48})


def test_pm_hours_missing_duplicates_and_station_weighting():
    raw = pm_rows()
    daily, unmatched, stations = normalize_pm(raw, RegionMapper())
    assert daily.date.iloc[0] == pd.Timestamp('2024-02-29')
    assert daily.pm25.iloc[0] == 20 and daily.station_count.iloc[0] == 2
    assert unmatched.empty
    background = raw.iloc[:1].copy()
    background['망'] = '국가배경농도'
    overlapping = pd.concat([raw, background], ignore_index=True)
    assert normalize_pm(overlapping, RegionMapper())[0].pm25.iloc[0] == 20
    raw.loc[24:30, 'PM25'] = -999
    daily, _, _ = normalize_pm(raw, RegionMapper())
    assert daily.pm25.iloc[0] == 10 and daily.station_count.iloc[0] == 1
    with pytest.raises(ValueError, match='duplicate'):
        normalize_pm(pd.concat([raw, raw.iloc[:1]], ignore_index=True), RegionMapper())
    raw['망'] = '도로변대기'
    daily, _, _ = normalize_pm(raw, RegionMapper())
    assert daily.empty


def emission_fixture():
    return pd.DataFrame({'sgg_code': ['11110', '11140', '11170'], 'sector': ['도로이동오염원']*3,
                         'year': [2023]*3, 'nox_tpy': [100., 200., 300.]})


def policy():
    return PolicyScenario('ev_transition', ('11110',), '2024-01-01', '2024-12-31', 20)


def test_policy_null_calibration_overlap_bounds_and_dates():
    base = emission_fixture()
    result = simulate_regional(base, edges(), list(base.sgg_code), [policy()], '2024-06-01', 2023)
    assert result.delta_emission_tpy.tolist() == pytest.approx([-20, 0, 0])
    assert result.delta_pm25.isna().all()
    kwargs = dict(sensitivity=(.01, .02, .03))
    together = simulate_regional(base, edges(), list(base.sgg_code), [policy(), policy()], '2024-06-01', 2023, **kwargs)
    assert together.delta_emission_tpy.iloc[0] == pytest.approx(-36)  # multiplicative, not -40
    assert (together.delta_pm25_low <= together.delta_pm25).all()
    assert (together.delta_pm25 <= together.delta_pm25_high).all()
    assert together.result_status.eq('assumption_only').all()
    before = simulate_regional(base, edges(), list(base.sgg_code), [policy()], '2023-12-31', 2023, **kwargs)
    assert before.delta_emission_tpy.sum() == 0
    assert policy().fraction('2025-01-01') == .2  # adopted EV stock persists
    assert replace(policy(), policy_type='industrial_control', effect_mode='temporary').fraction('2025-01-01') == 0
    assert replace(policy(), policy_type='industrial_control', effect_mode='persistent').fraction('2025-01-01') == .2
    assert replace(policy(), reduction_pct=0).fraction('2024-05-01') == 0
    with pytest.raises(ValueError):
        replace(policy(), targets=('99999',)).validate(list(base.sgg_code))
    with pytest.raises(ValueError):
        vehicle_share(200, 100)
    base.loc[0, 'nox_tpy'] = np.nan
    with pytest.raises(ValueError, match='lacks'):
        simulate_regional(base, edges(), list(base.sgg_code), [policy()], '2024-06-01', 2023)


def test_registry_contract():
    frame = pd.DataFrame([{'policy_id': 'p', 'policy_type': 'ev_transition', 'sgg_code': '11110',
                           'start_date': '2024-01-01', 'end_date': '2024-12-31', 'actual_output': 50,
                           'unit': 'vehicles', 'source_url': 'https://example.org/evidence', 'quality_flag': 'verified'}])
    assert validate_policies(frame, ['11110']).training_eligible.all()
    frame['actual_output'] = np.nan
    with pytest.raises(ValueError):
        validate_policies(frame, ['11110'])


def test_weather_rejects_utc_and_incomplete_hours(tmp_path, monkeypatch):
    from clicomap.pipeline import inputs
    from clicomap.pipeline.common import WEATHER_COLUMNS
    monkeypatch.setattr(inputs, 'PROCESSED', tmp_path / 'output')
    row = dict(zip(WEATHER_COLUMNS, [20., 10., 1000., 2., 1., 500., 0.]))
    row.update(sgg_code='11110', date='2024-02-29', timezone='UTC', hour_count=24,
               valid_hours=24, aggregation='native_grid_polygon_mean')
    path = tmp_path / 'weather.csv'
    pd.DataFrame([row]).to_csv(path, index=False)
    with pytest.raises(ValueError, match='KST'):
        ingest_weather([path])
    row.update(timezone='Asia/Seoul', valid_hours=23)
    pd.DataFrame([row]).to_csv(path, index=False)
    ingest_weather([path])
    out = pd.read_parquet(tmp_path / 'output' / 'weather_sgg_daily.parquet')
    assert out.pblh_m.isna().all()


def test_baseline_future_and_twfe_absorbed_regressor():
    from clicomap.pipeline.common import WEATHER_COLUMNS
    rng = np.random.default_rng(10)
    dates = pd.date_range('2020-01-01', periods=500)
    data = pd.MultiIndex.from_product([['11110', '11140', '11170'], dates], names=['sgg_code', 'date']).to_frame(index=False)
    for col in WEATHER_COLUMNS:
        data[col] = rng.normal(size=len(data))
    data['pm25'] = data.sgg_code.map({'11110': 10., '11140': 15., '11170': 20.}) + data.u10_ms * 2 + rng.normal(0, .1, len(data))
    train = data[data.date < '2021-01-01'].copy()
    test = data[data.date >= '2021-01-01'].copy()
    model = ForecastBaseline().fit(train)
    prediction = model.predict(test)
    assert np.mean(np.abs(prediction - test.pm25)) < .2
    # Purely date-varying LRTT is absorbed by date fixed effects.
    data['lrtt'] = (data.date - dates[0]).dt.days.astype(float)
    with pytest.raises(ValueError, match='Absorbed'):
        two_way_fit(data, ['lrtt'])
    fit = two_way_fit(data, ['u10_ms'])
    assert abs(fit.coefficient.iloc[0] - 2) < .05
    design, names = event_design(data, ['11110'], '2020-07-01')
    assert 'event_pre_1' not in names
    assert design.loc[design.sgg_code.eq('11140'), names].to_numpy().sum() == 0


def test_duplicate_codes_fail():
    with pytest.raises(ValueError):
        validate_keys(pd.DataFrame({'sgg_code': ['11110']*2, 'date': ['2024-01-01']*2}))


def test_station_address_reference_never_uses_code_alone():
    crosswalk = pd.DataFrame([{'station_code': 'test_station', 'address_key': station_address_key('인천 동구 금곡로 67(송림동)'), 'sgg_code': '28140'}])
    m = RegionMapper(station_crosswalk=crosswalk)
    assert m.resolve('인천 제물포구', '인천 제물포구 금곡로 67(송림동)', 'test_station') == '28140'
    assert m.resolve('인천 제물포구', '인천 제물포구 다른길 12', 'test_station') is None
    assert m.resolve('인천 제물포구', '인천 제물포구 금곡로 67(송림동)', 'new_station') is None


def test_asos_hourly_qc_vectors_and_daily_rain():
    from clicomap.pipeline.asos import normalize_asos, normalize_daily_rain
    raw = pd.DataFrame({'지점': ['108']*24, '일시': pd.date_range('2024-02-29 01:00', periods=24, freq='h'),
                        '기온(°C)': [20.]*24, '습도(%)': [50.]*24, '현지기압(hPa)': [1000.]*24,
                        '풍속(m/s)': [2.]*24, '풍향(16방위)': [270.]*24, '강수량(mm)': [0.]*24})
    daily = normalize_asos(raw)
    assert daily.date.iloc[0] == pd.Timestamp('2024-02-29')
    assert daily.u10_ms.iloc[0] == pytest.approx(2)
    assert daily.v10_ms.iloc[0] == pytest.approx(0, abs=1e-10)
    assert daily.precipitation_mm.iloc[0] == 0
    assert 9 < daily.dewpoint_temperature_2m_c.iloc[0] < 10
    raw['기온 QC플래그'] = [1]*7 + [0]*17
    raw.loc[0, '강수량(mm)'] = np.nan
    bad = normalize_asos(raw)
    assert bad.temperature_2m_c.isna().all() and bad.precipitation_mm.isna().all()
    rain = normalize_daily_rain(pd.DataFrame({'지점': ['108', '108'], '일시': ['2024-02-28', '2024-02-29'], '일강수량(mm)': [0., np.nan]}))
    assert rain.daily_rain_mm.iloc[0] == 0 and pd.isna(rain.daily_rain_mm.iloc[1])
    with pytest.raises(ValueError):
        normalize_asos(pd.concat([raw, raw.iloc[:1]]))


def test_real_panel_gate_and_baseline_artifacts(tmp_path, monkeypatch):
    from clicomap.pipeline import inputs, model
    from clicomap.pipeline.common import WEATHER_COLUMNS
    monkeypatch.setattr(inputs, 'PROCESSED', tmp_path)
    monkeypatch.setattr(model, 'DATA', tmp_path)
    rng = np.random.default_rng(41)
    frame = pd.MultiIndex.from_product([['11110', '11140', '11170', '11200'], pd.date_range('2024-01-01', '2025-12-31')], names=['sgg_code', 'date']).to_frame(index=False)
    for col in WEATHER_COLUMNS:
        frame[col] = rng.normal(size=len(frame))
    frame['pm25'] = 20 + 2 * frame.u10_ms + rng.normal(0, .1, len(frame))
    pm = frame[['sgg_code', 'date', 'pm25']].assign(is_real=True, source='AirKorea test fixture')
    weather = frame[['sgg_code', 'date', *WEATHER_COLUMNS]].assign(source='KMA ASOS')
    weather['pblh_m'] = np.nan
    pm.to_parquet(tmp_path / 'pm25_sgg_daily.parquet', index=False)
    weather.to_parquet(tmp_path / 'weather_sgg_daily.parquet', index=False)
    inputs.build_panel()
    panel = pd.read_parquet(tmp_path / 'model_panel.parquet')
    assert panel.training_eligible.all()  # ASOS alone can omit PBLH
    report = model.train_baseline(tmp_path / 'model_panel.parquet', test_year=2025)
    assert report['temporal_test']['rmse'] < .2
    assert report['spatial_temporal_holdout']['rmse'] < .2
    assert not report['policy_effect_validated']
    artifact = json.loads((tmp_path / 'models' / 'baseline' / 'model.json').read_text())
    assert 'pblh_m' not in artifact['weather_columns']
    weather['source'] = 'ECMWF/ERA5/HOURLY'
    weather.to_parquet(tmp_path / 'weather_sgg_daily.parquet', index=False)
    inputs.build_panel()
    assert not pd.read_parquet(tmp_path / 'model_panel.parquet').training_eligible.any()


def test_policy_diagnostics_fail_safely_without_evidence(tmp_path, monkeypatch):
    from clicomap.pipeline import diagnostics
    monkeypatch.setattr(diagnostics, 'PROCESSED', tmp_path)
    with pytest.raises(ValueError, match='required'):
        diagnostics.diagnose('ev_transition')


def test_asos_adapter_with_official_rain(tmp_path, monkeypatch):
    from clicomap.pipeline import asos
    from clicomap.pipeline.common import boundaries
    geo = boundaries().iloc[:2]
    monkeypatch.setattr(asos, 'PROCESSED', tmp_path / 'output')
    monkeypatch.setattr(asos, 'boundaries', lambda: geo)
    raw = pd.DataFrame({'지점': ['108']*24, '일시': pd.date_range('2024-02-29 01:00', periods=24, freq='h'),
                        '기온(°C)': [20.]*24, '습도(%)': [50.]*24, '현지기압(hPa)': [1000.]*24,
                        '풍속(m/s)': [2.]*24, '풍향(16방위)': [270.]*24, '강수량(mm)': [np.nan]*24})
    hourly, station, rain = [tmp_path / f'{name}.csv' for name in ['hourly', 'station', 'rain']]
    raw.to_csv(hourly, index=False, encoding='cp949')
    pd.DataFrame({'station_code': ['108'], 'latitude': [37.57], 'longitude': [126.97]}).to_csv(station, index=False)
    pd.DataFrame({'지점': ['108'], '일시': ['2024-02-29'], '일강수량(mm)': [3.2]}).to_csv(rain, index=False)
    asos.ingest_asos([hourly], station, rain)
    out = pd.read_parquet(tmp_path / 'output' / 'weather_sgg_daily.parquet')
    assert len(out) == 2 and out.is_interpolated.all()
    assert out.precipitation_mm.tolist() == pytest.approx([3.2, 3.2])
    assert out.u10_ms.tolist() == pytest.approx([2., 2.])
    assert out.pblh_m.isna().all()
    assert out.quality_flag.eq('asos_idw').all()


def test_staggered_policy_diagnostic_is_not_pooled(tmp_path, monkeypatch):
    from clicomap.pipeline import diagnostics
    monkeypatch.setattr(diagnostics, 'PROCESSED', tmp_path)
    pd.DataFrame({'unused': [1]}).to_parquet(tmp_path / 'model_panel.parquet')
    pd.DataFrame({'policy_type': ['ev_transition']*2, 'training_eligible': [True]*2,
                  'start_date': pd.to_datetime(['2020-01-01', '2021-01-01'])}).to_parquet(tmp_path / 'policy_registry.parquet')
    with pytest.raises(ValueError, match='Staggered'):
        diagnostics.diagnose('ev_transition')
