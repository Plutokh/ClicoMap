import copy
import numpy as np
import pytest
from clicomap.scenarios.response_curve import RegionalResponseCurve


@pytest.fixture
def bundle():
    # Synthetic nonlinear and nonmonotone curves, not domestic model coefficients.
    return dict(schema_version='regional_response_curve_research_v1',bundle_id='synthetic_test',
        source_region_id='44',source_sector='Industry',pollutant_mode='source_model_sector_bundle',
        period='source_model_representative_four_months',construction_reductions=[0,.1,.2,.3],
        receptor_ids=['a','b'],receptor_names=['A','B'],
        coverage_fraction_by_receptor={'a':1.0,'b':.99999},
        delta_ug_m3=[[0,-1,-3,-6],[0,.2,-.1,.4]],production_enabled=False,
        validation=dict(interpolation_targets_passed=True,max_abs_error_by_receptor_ug_m3={'a':.01,'b':.02}),
        decision_difference_ug_m3=.5,conditions=['synthetic fixture'])


def test_paired_nonlinear_curve_uses_common_absolute_inventory(bundle):
    m=RegionalResponseCurve(bundle)
    out=m.compare(.1,.2)
    assert out['results'][0]['delta_ug_m3']==pytest.approx(-2)
    assert out['results'][0]['delta_ug_m3']!=m.compare(0,.1)['results'][0]['delta_ug_m3']
    assert m.compare(.15,.15)['results'][0]['delta_ug_m3']==0
    assert m.compare(.2,.1)['results'][0]['delta_ug_m3']==pytest.approx(2)


def test_positive_response_is_not_clamped_or_forced_monotone(bundle):
    out=RegionalResponseCurve(bundle).compare(.2,.3)
    assert out['results'][1]['delta_ug_m3']==pytest.approx(.5)
    assert out['confidence_interval'] is None
    assert not out['production_enabled'] and not out['causal_effect_validated']


@pytest.mark.parametrize('rate',[-.001,.301,np.nan,np.inf])
def test_extrapolation_and_invalid_input_rejected(bundle,rate):
    with pytest.raises(ValueError):RegionalResponseCurve(bundle).compare(0,rate)
    with pytest.raises(ValueError):RegionalResponseCurve(bundle).compare(rate,0)


@pytest.mark.parametrize('kwargs',[{'source_region_id':'11'},{'source_sector':'manufacturing_combustion'},
    {'pollutant_mode':'NOx'},{'period':'annual_2026'}])
def test_scope_change_is_rejected(bundle,kwargs):
    with pytest.raises(ValueError):RegionalResponseCurve(bundle).compare(0,.1,**kwargs)


def test_bad_bundle_is_not_accepted(bundle):
    b=copy.deepcopy(bundle);b['construction_reductions']=[0,.2,.1,.3]
    with pytest.raises(ValueError):RegionalResponseCurve(b)
    b=copy.deepcopy(bundle);b['delta_ug_m3'][0][0]=.1
    with pytest.raises(ValueError):RegionalResponseCurve(b)
    b=copy.deepcopy(bundle);b['validation']['interpolation_targets_passed']=False
    with pytest.raises(ValueError):RegionalResponseCurve(b)
    b=copy.deepcopy(bundle);b['validation']['max_abs_error_by_receptor_ug_m3']['a']=np.nan
    with pytest.raises(ValueError):RegionalResponseCurve(b)
    b=copy.deepcopy(bundle);b['coverage_fraction_by_receptor']['b']=.9
    with pytest.raises(ValueError):RegionalResponseCurve(b)
