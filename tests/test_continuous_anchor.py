"""Behavioral checks for chronological, target-free continuous-anchor inference."""
import copy
import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import mean_poisson_deviance
from clicomap.pipeline import continuous_anchor as ca
from clicomap.pipeline import continuous_anchor_blend as cb


class Constant:
    def __init__(self,value):self.value=value
    def predict(self,x):return np.full(len(x),self.value,dtype=float)


class Probability:
    def predict_proba(self,x):return np.tile([.6,.4],(len(x),1))


def inputs():
    x=pd.DataFrame({c:[1.,1.,1.] for c in ca.BASE_COLS},index=[900,901,902])
    x['sgg_code']=['11110','11140','11170']
    x['date']=pd.Timestamp('2025-01-01')
    x['cams_pm25_forecast']=[20.,20.,20.]
    x['pm_mean_01_20']=[40.,np.nan,np.nan]
    x['pm_mean_15_20']=[60.,60.,np.nan]
    return x


def point(family='ratio'):
    return {'family':family,'estimator':Constant(.5 if family=='ratio' else -5),
            'train_end':'2023-12-31','columns':ca.COLS}


def test_missing_recent_state_uses_available_mean_then_cams():
    features,anchor=ca.prepare(inputs())
    np.testing.assert_allclose(anchor,[42.5,50.,20.])
    assert features.loc[902,'cams_to_anchor']==1
    assert np.isnan(features.loc[902,'cutoff_to_anchor'])


@pytest.mark.parametrize('family',['additive','ratio'])
def test_amplitude_survives_constant_tree_correction(family):
    x=inputs()
    x['pm_mean_01_20']=[100.,200.,400.]
    x['pm_mean_15_20']=[100.,200.,400.]
    predicted,anchor=ca.predict_point(point(family),x)
    slope=.5 if family=='ratio' else 1.
    np.testing.assert_allclose(np.diff(predicted),slope*np.diff(anchor))
    assert np.all(np.diff(predicted)>0)


def test_poisson_ratio_weight_is_same_objective_on_concentration_scale():
    y=np.array([0.,3.,40.,300.]);a=np.array([1.,10.,25.,200.]);r=np.array([.2,.7,1.8,1.1])
    weighted=mean_poisson_deviance(y/a,r,sample_weight=a)*a.sum()/len(a)
    np.testing.assert_allclose(weighted,mean_poisson_deviance(y,a*r),rtol=1e-13)


@pytest.mark.parametrize('bad',['target','infinity','cams_missing','duplicate','training_overlap'])
def test_invalid_or_leaking_inputs_fail(bad):
    x=inputs()
    if bad=='target':x['pm25']=10.
    elif bad=='infinity':x.loc[900,'pm_max_01_20']=np.inf
    elif bad=='cams_missing':x.loc[900,'cams_pm25_forecast']=np.nan
    elif bad=='duplicate':x.loc[901,'sgg_code']=x.loc[900,'sgg_code']
    else:x['date']=pd.Timestamp('2023-12-31')
    with pytest.raises(ValueError):ca.predict_point(point(),x)


def test_release_gate_and_interval_nesting_with_noncontiguous_input_index(monkeypatch):
    bundle={'point':point(),'reference':{},'calibration_end':'2024-12-30',
            'offsets':{'90':9.,'95':1.},'probability':Probability()}
    monkeypatch.setattr(ca,'shifted_quantiles',lambda ref,x,p:np.tile([2.,3.,10.,11.],(len(x),1)))
    result=ca.predict(bundle,inputs())
    assert result.index.tolist()==[0,1,2]
    assert result.sgg_code.tolist()==inputs().sgg_code.tolist()
    assert np.all(result.lower_95<=result.lower_90)
    assert np.all(result.upper_95>=result.upper_90)
    assert np.all(result.lower_95>=0)
    unreleased=copy.deepcopy(bundle);unreleased['calibration_end']='2024-12-31'
    with pytest.raises(ValueError,match='not available'):ca.predict(unreleased,inputs())


def test_blend_limits_change_without_removing_continuous_signal():
    x=inputs();x['pm_mean_01_20']=[100.,200.,400.];x['pm_mean_15_20']=[100.,200.,400.]
    reference={'point':{'train_end':'2023-12-31','columns':ca.BASE_COLS,'estimator':Constant(20.)}}
    bundle={'component':point(),'reference':reference,'weight':.25}
    new,_=ca.predict_point(bundle['component'],x);blended,_=cb.point(bundle,x)
    np.testing.assert_allclose(blended,20.+.25*(new-20.))
    assert np.all(np.diff(blended)>0)
    bundle['weight']=2.
    with pytest.raises(ValueError,match='weight'):cb.point(bundle,x)


def test_blend_forecast_enforces_release_gate(monkeypatch):
    bundle={'calibration_end':'2024-12-31'}
    with pytest.raises(ValueError,match='not available'):cb.predict(bundle,inputs())
