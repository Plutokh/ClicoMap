from copy import deepcopy
import json
import math
from pathlib import Path

import pytest

from clicomap.planning.vehicle_cohorts import evaluate_cohorts, emission_factor, deterioration
from clicomap.data_access.road_activity import load_bundle, province_proxy
from clicomap.reporting import vehicle_cohort_report as report

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture
def factors():
    return json.loads((ROOT/'data/road_expansion/2026-10-22/reviewed_factors.json').read_text(encoding='utf-8'))['factors']


@pytest.fixture
def cohort():
    return dict(id='bus',vehicle_type='bus_large',fuel='diesel',model_month='2015-01',ambient_temperature_c=None,
        reference_total_vkt_km=1000.,policy_total_vkt_km=500.,
        reference_speed_bins=[dict(speed_kmh=50.,vkt_share=1.)],policy_speed_bins=[dict(speed_kmh=50.,vkt_share=1.)],
        device_reduction_fraction={'NOx':0.,'PM2.5':0.},device_basis='합성 시험: 장치 없음',activity_basis='합성 주행거리',assumption_note='합성 정책')


def run(c,f): return evaluate_cohorts([c],f,inventory_year=2023,assumptions_confirmed=True)


def test_independent_manual_bus_mass_and_immutability(cohort,factors):
    before=deepcopy((cohort,factors)); r=run(cohort,factors)
    # PDF376 NOx 112.1229*v^-1.6393; 8y age - 3y warranty = 5*2%.
    expected=1000*112.1229*50**-1.6393*1.10/1000
    assert r['totals']['NOx']['reference_kg']==pytest.approx(expected)
    assert r['totals']['NOx']['reduction_kg']==pytest.approx(expected/2)
    assert r['totals']['PM2.5']['reference_kg']==pytest.approx(.92*.0363*50**-.4727*1.25)
    assert (cohort,factors)==before
    assert r['ambient_pm25_change'] is None and r['health_benefit'] is None


def test_speed_mixture_is_not_coefficient_at_mean_speed(cohort,factors):
    cohort['reference_speed_bins']=[dict(speed_kmh=10.,vkt_share=.5),dict(speed_kmh=50.,vkt_share=.5)]
    r=run(cohort,factors)
    value=r['rows'][0]['reference_weighted_ef_g_km']
    assert value==pytest.approx((112.1229*10**-1.6393+112.1229*50**-1.6393)/2)
    assert not math.isclose(value,112.1229*30**-1.6393,rel_tol=.1)


def test_piecewise_cng_endpoint_and_month_boundary(cohort,factors):
    cohort.update(vehicle_type='bus_city',fuel='cng',model_month='2010-06')
    cohort['reference_speed_bins']=[dict(speed_kmh=55.,vkt_share=1.)]
    cohort['policy_speed_bins']=[dict(speed_kmh=55.01,vkt_share=1.)]
    r=run(cohort,factors)
    assert r['rows'][1]['reference_weighted_ef_g_km']==pytest.approx(.92*.0038)
    assert r['rows'][1]['policy_weighted_ef_g_km']==pytest.approx(.92*.0011)
    first=r['rows'][0]['reference_weighted_ef_g_km']
    cohort['model_month']='2010-07'
    assert first!=run(cohort,factors)['rows'][0]['reference_weighted_ef_g_km']


def test_temperature_and_unreviewed_branch_stop_entire_result(cohort,factors):
    cohort.update(vehicle_type='passenger_small',fuel='diesel',model_month='2010-01')
    with pytest.raises(ValueError,match='기온'): run(cohort,factors)
    cohort['ambient_temperature_c']=15
    assert run(cohort,factors)['totals']['NOx']['reference_kg']>0
    cohort['ambient_temperature_c']=5
    with pytest.raises(ValueError,match='미확보'): run(cohort,factors)
    cohort.update(model_month='2021-01',ambient_temperature_c=15)
    with pytest.raises(ValueError,match='미지원'): run(cohort,factors)


def test_policy_increase_is_signed_and_control_pollutants_separate(cohort,factors):
    cohort['policy_total_vkt_km']=2000
    cohort['device_reduction_fraction']={'NOx':0.,'PM2.5':1.}
    r=run(cohort,factors)
    assert r['totals']['NOx']['reduction_kg']<0
    assert r['totals']['PM2.5']['reference_kg']==0


@pytest.mark.parametrize('bad',[float('nan'),float('inf'),True,-1])
def test_invalid_distance_never_returns_partial_total(cohort,factors,bad):
    cohort['reference_total_vkt_km']=bad
    with pytest.raises(ValueError): run(cohort,factors)


def test_ambiguous_factors_and_bad_weight_cannot_be_ignored(cohort,factors):
    duplicate=deepcopy(next(f for f in factors if f['vehicle_type']=='bus_large' and f['pollutant']=='NOx' and f['model_start']=='2015-01'))
    duplicate['id']='duplicate'
    with pytest.raises(ValueError,match='중복'): run(cohort,factors+[duplicate])
    cohort['reference_speed_bins'][0]['vkt_share']=.8
    with pytest.raises(ValueError,match='합계'): run(cohort,factors)


def test_age_caps_and_pre2001():
    assert deterioration('bus_large','diesel','2001-01',2023,'NOx')==1.2
    assert deterioration('bus_large','diesel','2001-01',2023,'PM2.5')==1.5
    assert deterioration('passenger_small_mpi','gasoline','2001-01',2023,'NOx')==2
    assert deterioration('bus_large','diesel','2000-12',2023,'NOx')==1


def test_formula_safety_and_zero_distance(cohort,factors):
    for expression in [{'kind':'eval','code':'__import__("os")'}, {'kind':'constant','value':-1},{'kind':'power','a':True,'b':1}]:
        with pytest.raises(ValueError): emission_factor(expression,50)
    cohort['reference_total_vkt_km']=0.; cohort['policy_total_vkt_km']=0.
    assert run(cohort,factors)['totals']['NOx']['reference_kg']==0


def test_proxy_scope_missing_cng_and_frozen_report(cohort,factors):
    _,activity,versions=load_bundle()
    assert province_proxy(activity,'11680',2023,'passenger_small','diesel')['daily_km']==31
    assert province_proxy(activity,'26110',2023,'passenger_small','diesel')['region']=='BUSAN'
    assert province_proxy(activity,'11680',2023,'bus_city','cng') is None
    r=run(cohort,factors); record=report.freeze(r,{'label':'<script>test</script>'},versions,factors)
    assert '<script>test</script>' not in report.report_html(record)
    assert '&lt;script&gt;' in report.report_html(record)
    assert '조건부' in report.summary(record)
    record['result']['totals']['NOx']['reference_kg']=1
    with pytest.raises(ValueError,match='변경'): report.report_html(record)
