import json
import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline.common import ROOT, WEATHER_COLUMNS
from clicomap.pipeline.improvement_features import build_features, exact_lag
from clicomap.pipeline.model_improvement import (assess, columns_for, fit_candidate,
                                               predict, paired_week_bootstrap)


def sample_panel(days=12):
    x = pd.MultiIndex.from_product([pd.date_range('2020-01-01', periods=days), ['11110','26110']],
                                  names=['date','sgg_code']).to_frame(index=False)
    x['pm25'] = np.arange(len(x), dtype=float) + 2
    x['training_eligible'] = True
    x['pm_eligible'] = True
    for col in WEATHER_COLUMNS:
        x[col] = 1.0
    x['temperature_2m_c'] = 20.
    x['dewpoint_temperature_2m_c'] = 10.
    x['pblh_m'] = 400.
    geo = pd.DataFrame({'sgg_code':['11110','26110'], 'latitude':[37.5,35.2], 'longitude':[127.,129.]})
    return x, geo


def test_no_same_day_or_future_pm_in_predictors():
    x, geo = sample_panel()
    first = build_features(x, geo)
    changed = x.copy()
    cutoff = pd.Timestamp('2020-01-07')
    changed.loc[changed.date.ge(cutoff), 'pm25'] += 10000
    second = build_features(changed, geo)
    columns = columns_for(first, {'lags':True})
    pd.testing.assert_frame_equal(first.loc[first.date.le(cutoff), columns], second.loc[second.date.le(cutoff), columns])
    assert not first.loc[first.date.gt(cutoff), 'pm_lag1'].equals(second.loc[second.date.gt(cutoff), 'pm_lag1'])


def test_gap_is_not_previous_available_day():
    x, _ = sample_panel()
    x = x.loc[x.date.ne(pd.Timestamp('2020-01-05'))].reset_index(drop=True)
    lag = exact_lag(x, ['pm25'], 1)
    assert lag.loc[x.date.eq(pd.Timestamp('2020-01-06')), 'pm25'].isna().all()
    with pytest.raises(ValueError):
        exact_lag(x, ['pm25'], 0)


def test_quality_invalid_past_outcome_not_used():
    x, geo = sample_panel()
    x.loc[x.date.eq(pd.Timestamp('2020-01-04')), 'pm_eligible'] = False
    y = build_features(x, geo)
    assert y.loc[y.date.eq(pd.Timestamp('2020-01-05')), 'pm_lag1'].isna().all()
    assert y.loc[y.date.eq(pd.Timestamp('2020-01-05')), 'pm_national_lag1'].isna().all()


def test_weather_ablation_excludes_every_pm_predictor():
    x, geo = sample_panel()
    f = build_features(x, geo)
    assert not any(c.startswith('pm_') or c == 'pm25' for c in columns_for(f, {'lags':False}))


def test_poisson_roundtrip_and_nonnegative(tmp_path):
    import joblib
    x, geo = sample_panel(370)
    # Keep numeric values realistic for a tiny test, not a research dataset.
    x['pm25'] = 10 + np.sin(np.arange(len(x)) / 20) * 8
    f = build_features(x, geo)
    fitted = fit_candidate(f, {'name':'test', 'lags':True, 'max_iter':3, 'max_leaf_nodes':3})
    path = tmp_path / 'model.joblib'
    joblib.dump(fitted, path)
    predicted = predict(fitted, f)
    np.testing.assert_array_equal(predicted, predict(joblib.load(path), f))
    assert np.isfinite(predicted).all() and (predicted >= 0).all()
    assert fitted['estimator'].early_stopping is False
    assert not fitted['policy_effect_validated']


def test_criteria_fail_for_short_district_evidence_and_negative_predictions():
    x, _ = sample_panel(59)
    x['prediction'] = x.pm25
    x['previous_calendar_day_pm25'] = x.pm25 + 4
    x['training_region_month_mean'] = x.pm25 + 5
    criteria = json.loads((ROOT / 'examples/model_acceptance_v1.json').read_text())
    report = assess(x, criteria)
    assert report['criteria']['bias']
    assert not report['criteria']['districts']
    assert report['district_fraction_not_worse'] is None
    assert 'summer' in report['unassessed_seasons']
    x.loc[0, 'prediction'] = -1
    assert not assess(x, criteria)['criteria']['nonnegative_finite']


def test_bootstrap_is_paired_and_reproducible():
    x, _ = sample_panel(80)
    x['prediction'] = x.pm25 + 1
    x['reference'] = x.pm25 + 3
    first = paired_week_bootstrap(x, 'reference')
    assert first == paired_week_bootstrap(x, 'reference')
    assert first['upper'] == pytest.approx(-2)


def test_firms_utc_to_kst_type_confidence_and_invalid_frp():
    from clicomap.pipeline.firms_features import parse_detections
    raw = pd.DataFrame({'latitude':[35.]*5, 'longitude':[128.]*5,
        'acq_date':['2024-01-01']*5, 'acq_time':[1600]*5,
        'confidence':['n','h','l','n','n'], 'frp':[2.,3.,4.,5.,-1.], 'type':[0,0,0,2,0]})
    selected = parse_detections(raw)
    assert selected.frp.tolist() == [2.,3.]
    assert selected.date.eq(pd.Timestamp('2024-01-02')).all()
    raw.loc[0,'acq_time'] = 2460
    with pytest.raises(ValueError):
        parse_detections(raw)


def test_criterion_first_ranking_does_not_reward_failing_lower_rmse():
    from clicomap.pipeline.model_refinement import rank_key
    safe = {'folds':[{'report':{'failures':[],'overall':{'rmse':6.0}}}]}
    unsafe = {'folds':[{'report':{'failures':['high_pm_bias'],'overall':{'rmse':5.8}}}]}
    assert rank_key(safe) < rank_key(unsafe)


def test_high_pm_weights_use_only_training_labels(monkeypatch):
    from clicomap.pipeline import model_weighted
    captured = {}
    class Estimator:
        def __init__(self,**kwargs):
            captured['params'] = kwargs
        def fit(self,x,y,sample_weight):
            captured['weights'] = sample_weight.copy()
            captured['labels'] = y.to_numpy().copy()
            return self
    monkeypatch.setattr(model_weighted,'HistGradientBoostingRegressor',Estimator)
    x,geo = sample_panel(370)
    f = build_features(x,geo)
    model_weighted.fit(f,{'lags':True,'high_pm_weight':1.15})
    np.testing.assert_array_equal(captured['weights'],np.where(f.pm25.ge(35),1.15,1.))
    assert captured['params']['early_stopping'] is False
    assert captured['params']['loss'] == 'poisson'


def test_fresh_holdout_reuse_guard(tmp_path,monkeypatch):
    from clicomap.pipeline import model_weighted
    marker = tmp_path / 'models/improvement_v1/fresh_evaluation_started.json'
    marker.parent.mkdir(parents=True)
    marker.write_text('{}')
    monkeypatch.setattr(model_weighted,'DATA',tmp_path)
    with pytest.raises(ValueError,match='already accessed'):
        model_weighted.evaluate_fresh()


def test_intraday_state_uses_prior_kst_day_and_minimum_hours():
    from clicomap.pipeline.intraday_features import normalize_hourly_state
    class Mapper:
        def resolve(self,*args):
            return '11110'
    raw = pd.DataFrame({'지역':['서울 종로구']*24,'망':['도시대기']*24,'측정소코드':[111123]*24,
        '측정일시':[f'20250101{h:02d}' for h in range(1,25)],'PM25':np.arange(1,25,dtype=float),
        '주소':['서울 종로구 테스트']*24,'NO2':[.02]*24,'CO':[.5]*24,'O3':[.03]*24})
    daily,_ = normalize_hourly_state(raw,Mapper())
    assert daily.date.iloc[0] == pd.Timestamp('2025-01-02')
    assert daily.state_pm_late6_lag1.iloc[0] == pytest.approx(21.5)
    assert daily.state_pm_early6_lag1.iloc[0] == pytest.approx(3.5)
    assert daily.state_pm_late_minus_early_lag1.iloc[0] == pytest.approx(18)
    assert daily.state_no2_day_lag1.iloc[0] == pytest.approx(.02)
    raw.loc[raw.index >= 21,'PM25'] = -999
    incomplete,_ = normalize_hourly_state(raw,Mapper())
    assert pd.isna(incomplete.state_pm_late6_lag1.iloc[0])
    assert incomplete.state_pm_max_hour_lag1.iloc[0] == 21


def test_state_feature_selection_is_explicit():
    from clicomap.pipeline.model_state import configured_frame
    x = pd.DataFrame({'state_pm_late6_lag1':[10.],'state_no2_day_lag1':[.02],
                      'fire_local_frp_lag1':[5.],'u10_ms':[1.]})
    y = configured_frame(x,{'state':'pm','fire':False})
    assert list(y) == ['state_pm_late6_lag1','u10_ms']
    z = configured_frame(x,{'state':'none','fire':False})
    assert list(z) == ['u10_ms']


def test_upwind_pm_uses_source_to_receptor_direction():
    dates = pd.date_range('2020-01-01',periods=2)
    x = pd.MultiIndex.from_product([dates,['11110','11120','11130']],names=['date','sgg_code']).to_frame(index=False)
    x['pm25'] = [10.,20.,90.]*2
    x['pm_eligible'] = True
    x['training_eligible'] = True
    for name in WEATHER_COLUMNS:
        x[name] = 1.
    x['v10_ms'] = 0.
    geo = pd.DataFrame({'sgg_code':['11110','11120','11130'],'latitude':[36.]*3,'longitude':[126.,127.,128.]})
    out = build_features(x,geo)
    mid = out.sgg_code.eq('11120') & out.date.eq(dates[1])
    assert out.loc[mid,'pm_upwind_lag1'].iloc[0] == pytest.approx(10.)
    x['u10_ms'] = -1.
    out = build_features(x,geo)
    assert out.loc[mid,'pm_upwind_lag1'].iloc[0] == pytest.approx(90.)


def test_explicit_nonnegative_projection_preserves_rows(monkeypatch):
    from clicomap.pipeline.nonnegative_boosting import NonnegativeSquaredBoosting
    m = NonnegativeSquaredBoosting(loss='squared_error')
    monkeypatch.setattr(m,'predict_raw',lambda x:np.array([-3.,0.,4.]))
    np.testing.assert_array_equal(m.predict(None),[0.,0.,4.])
    np.testing.assert_array_equal(m.predict_raw(None),[-3.,0.,4.])
