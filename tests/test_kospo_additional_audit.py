import numpy as np
import pandas as pd
import pytest
from clicomap.pipeline.kospo_additional_audit import FUELS, generation_long, annual_generation, revise_fuel_history, reconcile_emissions
from clicomap.pipeline.kospo_audit import COLUMNS, normalize


def activity():
    d={'발전년월':['2020-01-01','2020-02-01']}
    for f in FUELS:
        d[f+'설비용량(kW)']=[1.0,1.0]
        d[f+'발전량(kWh)']=[744.0,696.0]
    return pd.DataFrame(d)


def test_leap_month_capacity_and_unit_conversion():
    x=generation_long(activity(),'hash')
    assert x.capacity_factor.eq(1).all()
    a=annual_generation(x)
    assert np.allclose(a.reported_subtotal_mwh,1.44)
    assert a.complete_annual_mwh.isna().all()  # partial year is not full year
    assert x.physical_unit_id.isna().all() and not x.policy_effect_eligible.any()


def test_missing_zero_and_impossible_capacity_are_separate():
    raw=activity();raw.loc[0,'소수력발전량(kWh)']=np.nan
    raw.loc[1,'소수력발전량(kWh)']=0
    raw.loc[0,'연료전지발전량(kWh)']=800
    raw.loc[1,'석탄설비용량(kW)']=0
    x=generation_long(raw,'hash')
    assert x.activity_status.value_counts().to_dict()=={'reported_positive':10,'capacity_factor_above_one':1,
        'missing_source_cell':1,'positive_generation_zero_capacity':1,'reported_zero':1}
    assert x.generation_kwh.isna().sum()==1
    assert x.loc[x.fuel_category.eq('small_hydro'),'generation_kwh'].sum(min_count=1)==0


def test_duplicate_month_rejected_before_join():
    raw=activity();raw.loc[1,'발전년월']='2020-01-01'
    with pytest.raises(ValueError,match='duplicate'):generation_long(raw,'hash')


@pytest.mark.parametrize('bad',[-1,np.inf])
def test_invalid_activity_rejected(bad):
    raw=activity();raw.loc[0,'석탄발전량(kWh)']=bad
    with pytest.raises(ValueError,match='nonfinite'):generation_long(raw,'hash')


def test_historical_fuel_revision_preserves_values_and_unresolved_gate():
    v1=normalize(pd.DataFrame([
        ['한국남부발전㈜남제주빛드림본부(복합)','11','2023-01',100,50,0],
        ['한국남부발전㈜신인천빛드림본부','3','2023-01',0,2,154]],columns=COLUMNS),'hash')
    x=revise_fuel_history(v1)
    assert x.reported_value_kg.equals(v1.reported_value_kg)
    assert x.v1_value_status.equals(v1.value_status)
    n=x.loc[x.plant_id.eq('namjeju_cc') & x.pollutant.ne('NOx')]
    assert n.value_status.eq('historical_fuel_measurement_unresolved').all()
    assert n.reviewed_value_kg.isna().all()
    assert x.value_status.eq('positive_conflicts_with_published_scope').sum()==1
    assert not x.policy_effect_eligible.any()


def test_multiple_editions_do_not_duplicate_raw_aggregation():
    x=pd.DataFrame({'month':['2023-01','2023-02'],'pollutant':['NOx','NOx'],'reported_value_kg':[600,900]})
    e=pd.DataFrame({'year':[2023,2023],'pollutant':['NOx','NOx'],'report_tonnes':[2,3]})
    r=reconcile_emissions(x,e)
    assert r.raw_reported_tonnes.tolist()==[1.5,1.5]
    assert r.within_integer_rounding.tolist()==[True,False]
    assert not r.scope_equivalence_verified.any()


def test_missing_reconciliation_year_fails():
    x=pd.DataFrame({'month':['2023-01'],'pollutant':['NOx'],'reported_value_kg':[1000]})
    e=pd.DataFrame({'year':[2022],'pollutant':['NOx'],'report_tonnes':[1]})
    with pytest.raises(ValueError,match='Missing'):reconcile_emissions(x,e)
