import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline import model_gfas as mg


def test_incomplete_sources_prevent_any_model_experiment(tmp_path,monkeypatch):
    monkeypatch.setattr(mg.gf,'OUT',tmp_path)
    monkeypatch.setattr(mg,'OUT',tmp_path/'must_not_exist')
    mg.write_json(tmp_path/'build_status.json',{'training_ready':False,'staged_months':8})
    with pytest.raises(ValueError,match='8/96'):
        mg.develop()
    assert not mg.OUT.exists()


def test_fallback_preserves_every_row_and_does_not_hide_model_failure():
    frame = pd.DataFrame({'gfas_source_present_lag2':[1,0,1,1],mg.gf.FEATURES[0]:[2.,np.nan,np.nan,3.]})
    result,used = mg.apply_fallback(np.array([10.,20.,30.,np.nan]),frame,[mg.gf.FEATURES[0]],np.array([1.,2.,3.,4.]))
    np.testing.assert_array_equal(result[:3],[10.,2.,3.])
    assert np.isnan(result[3]) and used.tolist() == [True,False,False,True]


def test_local_ablation_excludes_all_spatial_columns():
    frame = pd.DataFrame({c:[1.] for c in [*mg.gf.FEATURES,'gfas_source_present_lag2','pm_lag1']})
    local = mg.select_columns(frame,mg.CANDIDATES[0])
    assert set(local) == {mg.gf.FEATURES[0],'gfas_source_present_lag2','pm_lag1'}


def test_control_requires_exact_same_outcomes_and_population(tmp_path):
    test = pd.DataFrame({'sgg_code':['11110'],'date':[pd.Timestamp('2023-01-01')],'pm25':[20.]})
    path = tmp_path/'control.parquet'
    test.assign(prediction=18.).to_parquet(path,index=False)
    np.testing.assert_array_equal(mg.matched_control(path,test),[18.])
    with pytest.raises(AssertionError):
        mg.matched_control(path,test.assign(pm25=21.))
    with pytest.raises(ValueError,match='population'):
        mg.matched_control(path,test.assign(date=pd.Timestamp('2023-01-02')))
