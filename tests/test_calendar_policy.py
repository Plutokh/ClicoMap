"""Physical and financial boundaries of explicit-calendar policy calculations."""
from copy import deepcopy
import json
import pytest
from clicomap.planning.calendar_policy import assess,validate
from clicomap.planning.documents import fingerprint
from calendar_support import material,request


def chosen(doc):return next(p for p in doc['candidates'] if p['id']==doc['display_plan_id'])


def test_winter_and_summer_effects_use_real_monthly_weights_with_same_one_time_support():
    m=material();winter=assess(m,request());summer=assess(m,request(start='2027-05-01',end='2027-10-31'))
    p,q=chosen(winter),chosen(summer)
    assert p['public_cost_krw']==q['public_cost_krw']==60_000_000
    assert p['energy_by_shape']['national_monthly']['reference_gas_m3']>q['energy_by_shape']['national_monthly']['reference_gas_m3']
    assert p['energy_by_shape']['national_monthly']['reference_gas_m3']+q['energy_by_shape']['national_monthly']['reference_gas_m3']==pytest.approx(100*1000)
    assert validate(json.loads(json.dumps(winter)))==winter


def test_three_calendar_months_and_ninety_days_have_distinct_actual_start_dates():
    a=assess(material(),request(lead_days=None,lead_months=3));b=assess(material(),request(lead_days=90))
    assert a['unit_response']['calendar']['active_start']=='2027-02-01'
    assert b['unit_response']['calendar']['active_start']=='2027-01-30'
    assert chosen(a)['energy_by_shape']!=chosen(b)['energy_by_shape']


def test_a_prep_period_longer_than_the_window_never_prorates_cost_or_replaces_fixed_quantities():
    doc=assess(material(),request(lead_days=None,lead_months=7,budget_krw=50_000_000));p=chosen(doc)
    assert p['quantities']==[0,100] and p['public_cost_krw']==60_000_000
    assert p['constraint_flags']['budget']=='fail' and p['budget_gap_krw']==10_000_000
    assert p['minimum_reductions']['NOx']==p['maximum_reductions']['NOx']==0
    assert p['minimum_reductions']['SOx'] is None
    assert all(v['gas_reduction_m3']==0 for v in p['energy_by_shape'].values())


def test_user_gas_price_only_changes_the_separate_variable_fuel_cost_ledger():
    a=assess(material(),request());b=assess(material(),request(gas_price_krw_m3=1200))
    p,q=chosen(a),chosen(b)
    assert p['public_cost_krw']==q['public_cost_krw'] and p['scenario_effects_kg']==q['scenario_effects_kg']
    for shape in q['energy_by_shape']:
        assert p['energy_by_shape'][shape]['variable_cost_reduction_krw'] is None
        v=q['energy_by_shape'][shape];assert v['variable_cost_reduction_krw']==pytest.approx(v['gas_reduction_m3']*1200)


def test_optional_cap_reports_required_support_gap_without_censoring_the_required_plan():
    r=request(mode='min_cost',goal='NOx',minimum_tonnes={'NOx':.1},bus_quantity=None,boiler_quantity=None,bus_capacity=0)
    a=assess(material(),r);b=assess(material(),r|dict(budget_krw=1));p,q=chosen(a),chosen(b)
    assert p['public_cost_krw']>1 and p['quantities']==q['quantities']
    assert q['minimum_reductions']['NOx']>=.1 and q['budget_gap_krw']==q['public_cost_krw']-1
    assert all(v['eligibility_verified'] is False for v in a['candidates'])


def test_unknown_sox_target_does_not_become_zero_or_remove_fixed_execution():
    r=request(minimum_tonnes={'NOx':.1,'SOx':0.})
    fixed=assess(material(),r);p=chosen(fixed)
    assert p['quantities']==[0,100] and p['constraint_flags']['targets']=='unknown'
    optimum=assess(material(),r|dict(mode='min_cost',goal='NOx',bus_quantity=None,boiler_quantity=None))
    assert optimum['best_id'] is None and optimum['status']=='required_effect_unknown'


def test_zero_stock_is_a_no_additional_action_and_never_a_positive_optimization():
    doc=assess(material(),request(mode='max_reduction',goal='NOx',budget_krw=50_000_000,bus_quantity=None,boiler_quantity=None,bus_capacity=0,boiler_capacity=0))
    p=chosen(doc)
    assert p['quantities']==[0,0] and p['public_cost_krw']==0
    assert all(v==0 for v in p['minimum_reductions'].values())


def test_rehashing_a_changed_display_or_native_response_cannot_bypass_replay():
    doc=assess(material(),request());changed=deepcopy(doc)
    chosen(changed)['public_cost_krw']=1;changed.pop('seal');changed['seal']=fingerprint(changed)
    with pytest.raises(ValueError):validate(changed)


def test_a_known_boiler_co_target_is_not_claimed_optimal_over_unassessed_vehicle_co_effects():
    r=request(mode='min_cost',goal='CO',minimum_tonnes={'CO':.001},bus_quantity=None,boiler_quantity=None)
    doc=assess(material(),r)
    assert chosen(doc)['minimum_reductions']['CO']>=.001
    assert doc['complete_menu_optimal'] is False and doc['unassessed_actions']
    from clicomap.reporting.calendar_policy import summary
    assert '전체 연결 후보의 최적해는 확인 전' in summary(doc)


def test_monthly_process_matches_saved_scenarios_and_preserves_unknown_effects():
    from clicomap.reporting.calendar_process import build

    doc=assess(material(),request(bus_quantity=3,lead_days=None,lead_months=2))
    plan=chosen(doc)
    units=doc['unit_response']
    for case in units['scenarios']:
        trace=build(doc,plan,case,'NOx')
        assert trace['active_start']=='2027-01-01'
        assert [row['reduction_kg'] for row in trace['rows'][:2]]==[0,0]
        assert sum(row['reduction_kg'] for row in trace['rows'])==pytest.approx(plan['scenario_effects_kg'][case['id']]['NOx'])
        assert sum(row['vehicle_km'] for row in trace['rows'])==pytest.approx(3*units['unit_vehicle_vkt_km'])
        partial=build(doc,plan,case,'CO')
        assert partial['reduction_kg'] is None and all(row['reduction_kg'] is None for row in partial['rows'])
        assert any(row['boiler_reduction_kg'] for row in partial['rows'])


def test_saved_execution_comparison_reconciles_budget_and_monthly_changes():
    from clicomap.planning.funded_calendar_policy import assess as funded_assess
    from clicomap.reporting.calendar_process import compare
    from fiscal_support import request as funded_request

    doc = funded_assess(material(), funded_request(lead_days=None, lead_months=2))
    plan = chosen(doc)
    reference = next(candidate for candidate in doc['candidates'] if candidate['quantities'] == [0, 33])
    case = doc['unit_response']['scenarios'][0]
    delta = compare(doc, plan, reference, case, 'NOx')
    assert [item['cost_delta'] for item in delta['actions']] == [15_775_000, 0]
    assert delta['cost_delta'] == plan['public_cost_krw'] - reference['public_cost_krw']
    assert sum(row['reduction_kg'] for row in delta['rows']) == pytest.approx(delta['reduction_kg'])
    assert [row['reduction_kg'] for row in delta['rows'][:2]] == [0, 0]
    assert all(row['gas_after_m3'] == 0 for row in delta['rows'])
    unknown = compare(doc, plan, reference, case, 'CO')
    assert unknown['reduction_kg'] is None
    assert all(row['reduction_kg'] is None and row['boiler_reduction_kg'] == 0 for row in unknown['rows'])
