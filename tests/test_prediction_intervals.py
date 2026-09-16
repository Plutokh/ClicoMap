import json

import joblib
import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline import prediction_intervals as pi
from clicomap.pipeline import model_intervals as mi
from clicomap.pipeline.common import WEATHER_COLUMNS


class ConstantEstimator:
    def predict(self, x):
        return np.full(len(x), 10.)


def calibration_rows():
    return pd.DataFrame({'sgg_code': ['11110'] * 100,
                         'date': pd.date_range('2024-01-01', periods=100),
                         'pm25': np.arange(100, dtype=float), 'prediction': np.full(100, 10.)})


def inference_case():
    frame = pd.DataFrame({'sgg_code': ['11110'] * 3,
                          'date': pd.date_range('2025-01-01', periods=3),
                          'region_id': [0] * 3, 'province_id': [11] * 3,
                          'year': [2025] * 3, 'month': [1] * 3, 'weekday': [2, 3, 4],
                          'pm_lag1': [5., np.nan, 7.], 'fire_frp_lag1': [1., 2., 3.]})
    for col in WEATHER_COLUMNS:
        frame[col] = 1.
    columns = [c for c in frame if c not in ('sgg_code', 'date')]
    calibration = pi.calibrate(calibration_rows(), '2023-12-31', 'test')
    bundle = {'model': {'estimator': ConstantEstimator(), 'columns': columns},
              'calibration': calibration, 'manifest': {'regions': {'11110': 0}}}
    return bundle, frame


def test_corrected_rank_is_not_interpolated_or_capped_for_small_sample():
    assert pi.corrected_quantile(np.arange(100), .90) == 90
    assert pi.corrected_quantile(np.arange(100), .95) == 95
    with pytest.raises(ValueError, match='Too few'):
        pi.corrected_quantile([1, 2], .95)
    for invalid in ([], [np.nan], [np.inf], [-1]):
        with pytest.raises(ValueError):
            pi.corrected_quantile(invalid, .90)


def test_training_calibration_and_test_cannot_overlap():
    rows = calibration_rows()
    with pytest.raises(ValueError, match='strictly after'):
        pi.calibrate(rows, '2024-01-01', 'test')
    calibration = pi.calibrate(rows, '2023-12-31', 'test')
    with pytest.raises(ValueError, match='overlapping'):
        pi.add_intervals(rows, calibration)
    with pytest.raises(ValueError, match='duplicate'):
        pi.calibrate(pd.concat([rows, rows.iloc[:1]]), '2023-12-31', 'test')


def test_calibration_does_not_silently_remove_failed_predictions():
    rows = calibration_rows()
    rows.loc[0, 'prediction'] = np.nan
    with pytest.raises(ValueError, match='do not discard'):
        pi.calibrate(rows, '2023-12-31', 'test')


def test_intervals_are_nested_nonnegative_and_do_not_use_evaluation_targets():
    calibration = pi.calibrate(calibration_rows(), '2023-12-31', 'test')
    test = pd.DataFrame({'sgg_code': ['11110'] * 3,
                         'date': pd.date_range('2025-01-01', periods=3),
                         'prediction': [0., 10., np.nan], 'pm25': [1., 3., 1000.]})
    first = pi.add_intervals(test, calibration)
    second = pi.add_intervals(test.assign(pm25=-999999.), calibration)
    cols = ['lower_90', 'upper_90', 'lower_95', 'upper_95']
    pd.testing.assert_frame_equal(first[cols], second[cols])
    assert first.lower_95.iloc[0] == 0
    assert (first.lower_95.iloc[:2] <= first.lower_90.iloc[:2]).all()
    assert (first.upper_95.iloc[:2] >= first.upper_90.iloc[:2]).all()
    assert first.loc[2, cols].isna().all()


def test_inference_needs_no_target_and_keeps_unavailable_rows():
    bundle, frame = inference_case()
    frame.loc[2, WEATHER_COLUMNS[0]] = np.nan
    result = pi.predict_frame(bundle, frame)
    assert len(result) == 3
    assert result.prediction.iloc[:2].tolist() == [10., 10.]
    assert result.status.iloc[2] == 'unavailable_weather'
    assert pd.isna(result.upper_95.iloc[2])
    assert result.missing_history_features.tolist() == [0, 1, 0]
    pd.testing.assert_frame_equal(result, pi.predict_frame(bundle, frame.assign(pm25=-999., training_eligible=False)))


def test_inference_rejects_missing_columns_unknown_district_and_infinite_features():
    bundle, frame = inference_case()
    with pytest.raises(ValueError, match='Missing columns'):
        pi.predict_frame(bundle, frame.drop(columns='pm_lag1'))
    with pytest.raises(ValueError, match='Unknown district'):
        pi.predict_frame(bundle, frame.assign(sgg_code='99999'))
    with pytest.raises(ValueError, match='Infinite'):
        pi.predict_frame(bundle, frame.assign(pm_lag1=np.inf))
    with pytest.raises(ValueError, match='encoding'):
        pi.predict_frame(bundle, frame.assign(region_id=1))
    with pytest.raises(ValueError, match='Calendar'):
        pi.predict_frame(bundle, frame.assign(year=2026))


def test_inference_rejects_duplicate_and_timezone_labels():
    bundle, frame = inference_case()
    with pytest.raises(ValueError, match='duplicate'):
        pi.predict_frame(bundle, pd.concat([frame, frame.iloc[:1]]))
    with pytest.raises(ValueError, match='timezone-naive'):
        pi.predict_frame(bundle, frame.assign(date=frame.date.dt.tz_localize('Asia/Seoul')))


def test_invalid_predictions_fail_instead_of_disappearing(monkeypatch):
    bundle, frame = inference_case()
    monkeypatch.setattr(pi, 'predict', lambda model, rows: np.full(len(rows), np.nan))
    with pytest.raises(ValueError, match='invalid predictions'):
        pi.predict_frame(bundle, frame)


def test_interval_coverage_denominator_and_score_include_misses():
    rows = pd.DataFrame({'pm25': [5., 20., 3.], 'lower_90': [0., 0., np.nan], 'upper_90': [10., 10., np.nan]})
    metrics = pi.interval_metrics(rows, '90')
    assert metrics['coverage'] == pytest.approx(1 / 3)
    assert metrics['valid_intervals'] == 2
    assert metrics['above_upper'] == 1
    assert metrics['mean_interval_score'] == pytest.approx(110.)


def test_week_bootstrap_preserves_whole_bad_weeks_and_is_deterministic():
    dates = pd.date_range('2025-01-06', periods=28)
    rows = pd.MultiIndex.from_product([dates, ['11110', '11120']], names=['date', 'sgg_code']).to_frame(index=False)
    rows['pm25'] = np.where(rows.date.lt('2025-01-20'), 5., 50.)
    rows['lower_90'] = 0.
    rows['upper_90'] = 10.
    result = pi.week_coverage_interval(rows, '90')
    assert result['blocks'] == 4
    assert result['lower'] == 0. and result['upper'] == 1.
    assert result == pi.week_coverage_interval(rows, '90')


def test_frozen_artifact_tampering_rejected_before_joblib_load(tmp_path, monkeypatch):
    monkeypatch.setattr(pi, 'ROOT', tmp_path)
    path = tmp_path / 'point_model.joblib'
    path.write_bytes(b'original model')
    stamp = {**pi.fingerprint(path), 'source_file': path.name}
    (tmp_path / 'freeze.json').write_text(json.dumps({'files': {'point_model': stamp}}))
    path.write_bytes(b'changed model')
    monkeypatch.setattr(joblib, 'load', lambda p: pytest.fail('Unpickled before verifying model hash'))
    with pytest.raises(ValueError, match='changed'):
        pi.load_bundle(tmp_path)


def test_refit_cannot_reuse_another_models_calibration(tmp_path, monkeypatch):
    monkeypatch.setattr(pi, 'ROOT', tmp_path)
    path = tmp_path / 'point_model.joblib'
    path.write_bytes(b'new point model')
    stamp = {**pi.fingerprint(path), 'source_file': path.name}
    cal_path = tmp_path / 'calibration.json'
    cal_path.write_text(json.dumps({'point_model_sha256': 'old point model'}))
    cal_stamp = {**pi.fingerprint(cal_path), 'source_file': cal_path.name}
    (tmp_path / 'freeze.json').write_text(json.dumps({'files': {'point_model': stamp, 'calibration': cal_stamp}}))
    monkeypatch.setattr(joblib, 'load', lambda p: pytest.fail('Unpickled mismatched point model'))
    with pytest.raises(ValueError, match='different point model'):
        pi.load_bundle(tmp_path)


def test_existing_experiment_refused_before_reading_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(mi, 'DATA', tmp_path)
    output = tmp_path / 'models/test'
    output.mkdir(parents=True)
    monkeypatch.setattr(mi, 'verified_inputs', lambda: pytest.fail('Read data before overwrite guard'))
    with pytest.raises(ValueError, match='already exists'):
        mi.run(output)
