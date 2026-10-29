from copy import deepcopy
import math
import pytest
from pathway_support import request,policy
from clicomap.planning.policy_pathways import assess,validate

def fixed(n=12,**changes):
    p=policy(n,orders=[1]+[0]*(n-1));p.update(changes)
    return request(n,mode='evaluate',policies=[p],budget_krw=[100000]+[0]*(n-1))

def test_commissioning_and_response_lag_do_not_delay_operation_payments():
    d=assess(fixed(12,lead_months=2,lag_months=3))
    assert all(x['effects']['NOx']['known_low_kg']==0 for x in d['monthly'][:5])
    assert d['monthly'][5]['effects']['NOx']['known_low_kg']==5
    assert d['monthly'][2]['operation_krw']==100
    assert d['monthly'][0]['installation_krw']==10000
    assert d['nominal_spend_krw']==11000

def test_exponential_ramp_and_age_decay_are_not_linear_time_scaling():
    d=assess(fixed(24,ramp_months=3,decay_annual=.1))
    assert d['monthly'][0]['effects']['NOx']['known_low_kg']==pytest.approx(5*(1-math.exp(-1/3)))
    assert d['monthly'][12]['effects']['NOx']['known_low_kg']==pytest.approx(5*(1-math.exp(-13/3))*.9)
    assert d['totals']['SOx']['high_kg']<0

def test_lifetime_stops_effect_and_cost_but_suspending_new_orders_does_not():
    d=assess(fixed(24,life_months=6))
    assert d['totals']['NOx']['low_kg']==30 and d['nominal_spend_krw']==10600
    long=assess(fixed(24,life_months=36))
    assert long['totals']['NOx']['low_kg']==120
    assert long['tail_operation_krw']==1200
    delayed=assess(fixed(12,lead_months=18,life_months=36))
    assert delayed['tail_operation_krw']==3600  # construction months are not operation

def test_existing_installations_keep_effect_without_recharging_capital():
    r=fixed(12,orders=[0]*12,existing=[dict(quantity=2,age_months=30,activity_used=0)],life_months=36)
    d=assess(r)
    assert d['totals']['NOx']['low_kg']==60 and d['nominal_spend_krw']==1200
    assert all(x['installation_krw']==0 for x in d['monthly'])

def test_integer_optimizer_reserves_future_operation_and_cannot_borrow_future_budget():
    r=request(12,budget_krw=[11000]+[0]*11)
    d=assess(r)
    assert d['orders']['facility'][0]==0  # 11200 needed at month 0; later installation can fit
    assert d['nominal_spend_krw']<=11000
    r['budget_krw']=[0]*6+[20000]+[0]*5
    d=assess(r);assert sum(d['orders']['facility'][:6])==0
    assert not d['violations'] and d['solver']['status']=='optimal_within_declared_model'

def test_carryover_and_expiry_change_possible_investments():
    r=request(24,budget_krw=[6000]+[0]*11+[6000]+[0]*11)
    yes=assess(r);no=assess(r|{'carryover':False})
    assert sum(yes['orders']['facility'])==1 and sum(no['orders']['facility'])==0

def test_specified_schedule_preserved_even_if_it_exceeds_budget_and_delivery_limit():
    r=fixed(12,orders=[10]+[0]*11);r['budget_krw']=[1000]+[0]*11
    d=assess(r)
    assert d['orders']['facility'][0]==10 and d['status']=='specified_plan_violates_constraints'
    assert {'budget','delivery_capacity'}<={v['kind'] for v in d['violations']}
    r['mode']='max_reduction';d=assess(r)
    assert d['status']=='diagnostic_no_feasible_plan' and d['solver']['reason']=='fixed_orders_exceed_declared_delivery'

def test_deadline_and_multi_species_infeasibility_are_explicit():
    r=request(12,targets=[dict(month=0,species='NOx',minimum_kg=1000,kind='cumulative')])
    d=assess(r)
    assert d['status']=='diagnostic_no_feasible_plan' and d['targets'][0]['status']=='fail'
    assert d['solver']['status']=='infeasible'
    r['policies'][0]['effects_annual_kg']['nominal']['NH3']=None
    r['targets']=[dict(month=11,species='NH3',minimum_kg=1,kind='cumulative')]
    with pytest.raises(ValueError,match='NH3'):assess(r)

def test_unknown_species_is_partial_not_zero_and_known_component_is_retained():
    d=assess(fixed())
    assert d['totals']['NH3']['low_kg'] is None
    assert d['totals']['NH3']['unknown_policies']==['합성 설비']
    assert d['monthly'][0]['cumulative_low_kg']['NH3'] is None

def test_minimum_cost_requires_target_effect_not_an_unused_priority_species():
    p=policy(12,effects_annual_kg={'one':{'NH3':120.}},opex_krw=[0]*12)
    r=request(12,policies=[p],goal='NOx',mode='min_cost',targets=[dict(month=11,species='NH3',minimum_kg=10,kind='cumulative')])
    d=assess(r);assert d['targets'][0]['status']=='pass' and d['totals']['NOx']['low_kg'] is None

def test_observation_rule_requires_explicit_value_and_changes_only_future_allocations():
    r=request(24,rules=[dict(at_month=11,from_month=12,indicator='uptake',operator='lt',threshold=.5,budget_multiplier=2)])
    with pytest.raises(ValueError,match='관측값'):assess(r)
    r['observations']=[dict(month=11,indicator='uptake',value=.3,basis='scenario',source='합성 미래 실패 경우')]
    d=assess(r);assert d['monthly'][12]['budget_krw']==200000 and d['monthly'][0]['budget_krw']==100000
    assert d['branch_events'][0]['basis']=='scenario' and not d['observation_used_as_causal_effect']
    r['observations'][0]['basis']='observed'
    with pytest.raises(ValueError,match='미래 월'):assess(r)

def test_future_success_and_failure_cannot_change_pre_observation_installations():
    r=request(24,rules=[dict(at_month=11,from_month=12,indicator='uptake',operator='lt',threshold=.5,budget_multiplier=2)],
      observations=[dict(month=11,indicator='uptake',value=.3,basis='scenario',source='미래 실패 경우')])
    failure=assess(r);success=deepcopy(r);success['observations'][0]['value']=.8;success=assess(success)
    assert failure['orders']['facility'][:12]==success['orders']['facility'][:12]
    assert failure['solver']['method']=='rolling_horizon_cohort_milp'

def test_budget_cut_does_not_delete_committed_cohorts_to_hide_operation_deficit():
    r=request(24,rules=[dict(at_month=11,from_month=12,indicator='uptake',operator='lt',threshold=.5,budget_multiplier=0)],
      observations=[dict(month=11,indicator='uptake',value=.3,basis='scenario',source='삭감 경우')],carryover=False)
    d=assess(r)
    assert sum(d['orders']['facility'][:12])>0
    assert d['status']=='diagnostic_no_feasible_plan' and any(v['kind']=='budget' for v in d['violations'])

def test_joint_pool_caps_prevent_double_counting():
    a=policy(12,id='a',pool='same',opex_krw=[0]*12)
    b=policy(12,id='b',pool='same',opex_krw=[0]*12)
    r=request(12,policies=[a,b])
    with pytest.raises(ValueError,match='공동 물질별'):assess(r)
    r['source_limits']=[dict(pool='same',species=s,monthly_kg=[20]*12) for s in ('NOx','PM2.5','SOx')]
    d=assess(r)
    assert d['totals']['NOx']['high_kg']<=240+1e-4 and not d['violations']

def test_frozen_past_is_not_optimized_away_and_discount_is_separate():
    p=policy(24,orders=[1]+[0]*11+[None]*12)
    d=assess(request(24,policies=[p],frozen_months=12))
    assert d['orders']['facility'][:12]==[1]+[0]*11
    assert d['discounted_spend_krw']<d['nominal_spend_krw']

def test_document_replay_and_tampering():
    d=assess(fixed());assert validate(d)==d
    broken=deepcopy(d);broken['monthly'][0]['spend_krw']=0
    with pytest.raises(ValueError):validate(broken)

@pytest.mark.parametrize('change',[{'budget_krw':[-1]*12},{'discount_rate':float('nan')},{'months':121}])
def test_invalid_contracts_rejected(change):
    with pytest.raises((ValueError,TypeError)):assess(request(12,**change))
