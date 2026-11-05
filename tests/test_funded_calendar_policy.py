"""Real physical responses, separate fiscal constraints and exact native replay."""
from copy import deepcopy
import json
import pytest
from clicomap.planning.funded_calendar_policy import assess,validate
from clicomap.planning.calendar_policy import assess as legacy_assess
from clicomap.planning.documents import fingerprint
from fiscal_support import material,request,selected


def test_separate_funds_change_the_choice_and_do_not_become_an_invented_total_budget():
    m=material();r=request();doc=assess(m,r);p=selected(doc)
    assert p['quantities']==[1,33] and p['public_cost_krw']==35_575_000
    assert all(x['status']=='pass' for x in p['resource_ledger'])
    assert validate(json.loads(json.dumps(doc)))==doc
    no_total=assess(m,r|dict(budget_krw=None));p=selected(no_total)
    assert p['quantities']==[1,33] and p['constraint_flags']['budget']=='not_set'
    assert no_total['actual_aggregate_public_budget_krw'] is None
    assert no_total['computational_public_cost_bound_krw']!=50_000_000


def test_fixed_execution_is_not_optimized_down_when_the_vehicle_fund_is_exceeded():
    doc=assess(material(),request(mode='fixed_effect',bus_quantity=3,boiler_quantity=4));p=selected(doc)
    assert p['quantities']==[3,4] and p['public_cost_krw']==49_725_000
    assert p['constraint_flags']['resources']=='fail'
    assert p['resource_ledger'][0]['gap']==17_325_000
    assert p['conditional_constraints_satisfied'] is False


@pytest.mark.parametrize('focus,q',[('boiler',[0,83]),('vehicle',[3,0])])
def test_policy_focus_excludes_the_unrequested_technology_without_claiming_zero_stock(focus,q):
    doc=assess(material(),request(policy_focus=focus,policy_fund_caps_krw={}));p=selected(doc)
    assert p['quantities']==q and doc['request']['bus_capacity'] is None and doc['request']['boiler_capacity'] is None
    excluded=doc['unit_response']['actions'][0 if focus=='boiler' else 1]
    assert excluded['capacity']==0 and '실제 적격 재고' in excluded['capacity_basis']


def test_earmark_for_the_only_requested_policy_needs_no_unrequested_policy_budget():
    doc=assess(material(),request(policy_focus='boiler',policy_fund_caps_krw={'boiler':20_000_000},budget_krw=None))
    assert selected(doc)['quantities']==[0,33]
    with pytest.raises(ValueError,match='각 후보'):
        assess(material(),request(policy_fund_caps_krw={'boiler':20_000_000},budget_krw=None))


def test_unfunded_minimum_support_keeps_the_goal_and_reports_the_aggregate_gap():
    doc=assess(material(),request(policy_focus='boiler',policy_fund_caps_krw={},mode='min_cost',minimum_tonnes={'NOx':.1},budget_krw=None))
    p=selected(doc);assert p['quantities'][0]==0 and p['minimum_reductions']['NOx']>=.1 and p['constraint_flags']['budget']=='not_set'
    limited=assess(material(),doc['request']|dict(budget_krw=1_000_000));p=selected(limited)
    assert p['minimum_reductions']['NOx']>=.1 and p['constraint_flags']['budget']=='fail' and p['budget_gap_krw']>0


def test_failed_target_under_hard_policy_funds_has_a_distinct_attainable_diagnostic():
    doc=assess(material(),request(mode='min_cost',minimum_tonnes={'NOx':1},budget_krw=1_000_000));p=selected(doc)
    assert doc['status']=='infeasible_with_declared_funds' and doc['best_id'] is None
    assert p['id']==doc['diagnostic_plan_id'] and p['constraint_flags']['targets']=='fail'
    assert p['public_cost_krw']<=1_000_000 and all(x['status']=='pass' for x in p['resource_ledger'])


def test_unknown_required_species_never_becomes_a_fiscal_infeasibility_or_zero_effect():
    doc=assess(material(),request(minimum_tonnes={'NOx':.1,'SOx':0}))
    assert doc['status']=='required_effect_unknown' and not doc['complete_menu_optimal'] and selected(doc) is None
    assert all(a['species']==['SOx'] for a in doc['unassessed_actions'])


def test_the_unrestricted_choice_and_legacy_record_replay_remain_unchanged():
    m=material();r=request(policy_fund_caps_krw={});new=assess(m,r)
    old=legacy_assess(m,{k:v for k,v in r.items() if k not in ('policy_fund_caps_krw','policy_focus')})
    assert selected(new)['quantities']==selected(old)['quantities']==[3,4]
    from clicomap.planning.calendar_policy import validate as validate_old
    assert validate_old(json.loads(json.dumps(old)))==old


def test_rehashing_a_fund_ceiling_or_output_cannot_bypass_native_replay():
    original=assess(material(),request())
    for target in ('resource','effect'):
        doc=deepcopy(original)
        if target=='resource':doc['resource_limits'][0]['upper']+=1
        else:doc['candidates'][0]['resource_ledger'][0]['amount']+=1
        doc.pop('seal');doc['seal']=fingerprint(doc)
        with pytest.raises(ValueError):validate(doc)
