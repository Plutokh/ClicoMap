"""Synthetic fixtures only: never write invented observations to production data."""
import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline.common import WEATHER_COLUMNS, daily_dates
from clicomap.pipeline.model import ForecastBaseline, scores
from clicomap.pipeline.baseline_validation import (
    geographic_block, paired_scores, previous_day_observation, seasonal_prediction)


def sample():
    rng = np.random.default_rng(912)
    frame = pd.MultiIndex.from_product([['11110', '11140', '26110'],
        pd.date_range('2023-01-01', '2024-12-31')], names=['sgg_code', 'date']).to_frame(index=False)
    for name, center in zip(WEATHER_COLUMNS, [15, 8, 1010, 2, 1, 500, 3]):
        frame[name] = center + rng.normal(0, .5, len(frame))
    frame['pm25'] = 20 + frame.u10_ms * 2 + rng.normal(0, .1, len(frame))
    return frame


@pytest.mark.parametrize('value', [np.nan, np.inf, -np.inf])
def test_prediction_rejects_nonfinite(value):
    frame = sample()
    fitted = ForecastBaseline().fit(frame)
    bad = frame.iloc[:1].copy()
    bad['u10_ms'] = value
    with pytest.raises(ValueError, match='Nonfinite prediction'):
        fitted.predict(bad)


def test_extrapolation_and_negative_outputs_are_flagged_not_clipped():
    frame = sample()
    fitted = ForecastBaseline().fit(frame)
    bad = frame.iloc[:1].copy()
    bad['u10_ms'] = -100
    diagnostic = fitted.predict_diagnostics(bad)
    assert diagnostic.weather_out_of_range.all()
    assert diagnostic.negative_prediction.all()
    assert not diagnostic.prediction_supported.any()
    assert diagnostic.prediction.iloc[0] < 0
    with pytest.warns(RuntimeWarning, match='training-range'):
        fitted.predict(bad)
    unseen = frame.iloc[:1].copy()
    unseen['sgg_code'] = '99999'
    with pytest.raises(ValueError, match='Unseen'):
        fitted.predict(unseen)
    assert fitted.predict_diagnostics(unseen, allow_unseen=True).unseen_region.all()


def test_partial_missing_pblh_is_not_silently_dropped():
    frame = sample()
    frame.loc[0, 'pblh_m'] = np.nan
    with pytest.raises(ValueError, match='Nonfinite training'):
        ForecastBaseline().fit(frame)


def test_artifact_roundtrip_and_training_only_preprocessing():
    frame = sample()
    train, test = frame[frame.date < '2024-01-01'], frame[frame.date >= '2024-01-01']
    model = ForecastBaseline().fit(train)
    original = model.artifact()
    changed = test.copy()
    changed['temperature_2m_c'] += 500
    model.predict_diagnostics(changed)
    assert model.artifact() == original
    restored = ForecastBaseline.from_artifact(original)
    np.testing.assert_allclose(restored.predict_diagnostics(test).prediction,
                               model.predict_diagnostics(test).prediction)
    original['scale']['u10_ms'] = 0
    with pytest.raises(ValueError, match='standardization'):
        ForecastBaseline.from_artifact(original)


def test_exact_previous_day_and_fair_reference_rows():
    panel = pd.DataFrame({'sgg_code': ['11110']*3,
                          'date': pd.to_datetime(['2025-01-01','2025-01-03','2025-01-04']),
                          'pm25': [10.,30.,40.], 'pm_eligible': [True,True,True]})
    values = previous_day_observation(panel, panel)
    assert values.iloc[:2].isna().all()  # No forward/backward filling through Jan 2.
    assert values.iloc[2] == 30
    panel['prediction'] = [100.,100.,42.]
    panel['previous'] = values
    paired = paired_scores(panel, 'previous')
    assert paired['n'] == 1
    assert paired['model']['mae'] == 2 and paired['reference']['mae'] == 10


def test_seasonal_reference_never_uses_test_outcomes():
    frame = sample()
    train, test = frame[frame.date < '2024-01-01'], frame[frame.date >= '2024-01-01'].copy()
    before = seasonal_prediction(train, test)
    test['pm25'] = 1000000
    pd.testing.assert_series_equal(before, seasonal_prediction(train, test))


def test_geographic_block_excludes_capital_and_fixed_buffer():
    frame = pd.DataFrame({'sgg_code':['11110','28110','41110','42110','26110','47110']})
    edges = pd.DataFrame({'source_sgg':['41110','41110'], 'receptor_sgg':['42110','47110'],
                          'distance_km':[20.,100.]})
    train, test, meta = geographic_block(frame, frame, frame.sgg_code, edges)
    assert set(test.sgg_code) == {'11110','28110','41110'}
    assert set(train.sgg_code) == {'26110','47110'}
    assert meta['buffer_excluded_codes'] == ['42110'] and meta['buffer_km'] == 30


@pytest.mark.parametrize('values', [['2025-01-01T01:00:00'], ['2025-01-01T00:00:00+09:00'], [None]])
def test_bad_calendar_labels_rejected(values):
    with pytest.raises(ValueError, match='daily labels'):
        daily_dates(pd.Series(values))


def test_scores_fail_on_missing_and_misaligned_vectors():
    for actual, predicted in [([1], [np.nan]), ([1,2], [1]), ([], [])]:
        with pytest.raises(ValueError, match='finite vectors'):
            scores(actual, predicted)


def test_panel_rejects_bad_values_and_keeps_missing(tmp_path, monkeypatch):
    from clicomap.pipeline import inputs
    monkeypatch.setattr(inputs, 'PROCESSED', tmp_path)
    base = sample().iloc[:4]
    pm = base[['sgg_code','date','pm25']].assign(is_real=True, source='test', quality_flag='observed')
    weather = base[['sgg_code','date',*WEATHER_COLUMNS]].assign(source='CDS/reanalysis-era5-single-levels', quality_flag='reanalysis')
    pm.loc[0,'pm25'] = np.inf
    weather.loc[1,'u10_ms'] = np.inf
    weather.loc[2,'quality_flag'] = 'invalid_or_incomplete_weather'
    pm.to_parquet(tmp_path/'pm25_sgg_daily.parquet',index=False)
    weather.to_parquet(tmp_path/'weather_sgg_daily.parquet',index=False)
    inputs.build_panel()
    result = pd.read_parquet(tmp_path/'model_panel.parquet')
    assert result.training_eligible.tolist() == [False,False,False,True]
    assert len(result) == 4 and (tmp_path/'panel_quality.json').exists()


def test_weather_rejects_excess_hours_and_preserves_interpolation(tmp_path, monkeypatch):
    from clicomap.pipeline import inputs
    monkeypatch.setattr(inputs, 'PROCESSED', tmp_path)
    raw = sample().iloc[:1][['sgg_code','date',*WEATHER_COLUMNS]]
    raw = raw.assign(timezone='Asia/Seoul',hour_count=24,valid_hours=48,
                     aggregation='test',is_interpolated=True)
    source = tmp_path/'weather.csv'
    raw.to_csv(source,index=False)
    inputs.ingest_weather([source])
    result = pd.read_parquet(tmp_path/'weather_sgg_daily.parquet')
    assert result.quality_flag.eq('invalid_or_incomplete_weather').all()
    assert result.is_interpolated.all()


def test_held_out_outcomes_cannot_change_saved_model(tmp_path):
    import json
    from clicomap.pipeline.baseline_validation import evaluate_baseline
    frame = sample().assign(training_eligible=True, is_real=True)
    path = tmp_path/'panel.parquet'
    frame.to_parquet(path,index=False)
    first = evaluate_baseline(path,2024,tmp_path/'first')
    frame.loc[frame.date.dt.year.eq(2024),'pm25'] += 100
    frame.to_parquet(path,index=False)
    second = evaluate_baseline(path,2024,tmp_path/'second')
    a = json.loads((tmp_path/'first/model.json').read_text())
    b = json.loads((tmp_path/'second/model.json').read_text())
    assert a == b
    assert first['temporal_test']['rmse'] < second['temporal_test']['rmse']
    assert not second['deployment_approved'] and not second['policy_effect_validated']
