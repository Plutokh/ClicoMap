from copy import deepcopy

import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline import model_transport_replay as mt


def report(rmse=8., coverage=.97, high_coverage=.7, bias=-8., score=35.):
    return {'point': {'rmse': rmse, 'mae': rmse / 2}, 'high_point': {'bias': bias},
            'intervals': {'95': {'overall': {'coverage': coverage, 'mean_interval_score': score},
                                'high_pm': {'coverage': high_coverage}}}}


def test_transport_can_reduce_overcoverage_but_must_protect_high_pm():
    one = {'cutoff_control': report(), 'cams': report(7., .95, .8, -7., 30.),
           'cams_gfas': report(6., .96, .6, -6., 29.)}
    chosen = mt.choose({'2023': deepcopy(one), '2024': deepcopy(one)})
    assert chosen == {'selected': 'cams', 'eligible': ['cutoff_control', 'cams']}
    one['cams']['high_point']['bias'] = -9.
    assert mt.choose({'2023': one})['selected'] == 'cutoff_control'


def test_forecast_transport_allowlist_does_not_include_observed_target_weather():
    for extra in mt.EXTRA.values():
        columns = [*mt.mr.COLUMNS, *extra]
        assert len(columns) == len(set(columns))
        assert not set(columns) & {'pm25', 'pm_lag1', 'temperature_2m_c', 'gfas_upwind_weighted_kg_lag2'}


def test_transport_inference_is_target_free_and_after_calibration():
    class Point:
        def predict(self, x):
            assert list(x) == ['cams_pm25_forecast']
            return x.cams_pm25_forecast.to_numpy()

    class Probability:
        def predict_proba(self, x):
            p = x[:, 0] / 100
            return np.column_stack([1 - p, p])

    model = {'estimator': Point(), 'probability': Probability(), 'columns': ['cams_pm25_forecast'],
             'train_end': '2022-12-31', 'probability_calibration_end': '2023-12-31'}
    x = pd.DataFrame({'date': pd.to_datetime(['2024-01-01']), 'cams_pm25_forecast': [20.]})
    a, b = mt.predict(model, x), mt.predict(model, x.assign(pm25=99999.))
    np.testing.assert_array_equal(a['base'], b['base'])
    np.testing.assert_array_equal(a['probability'], b['probability'])
    with pytest.raises(ValueError, match='calibration'):
        mt.predict(model, x.assign(date=pd.Timestamp('2023-12-31')))
