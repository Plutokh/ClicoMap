from copy import deepcopy
import pytest

from pathway_support import request,policy
from clicomap.planning import policy_pathways as v1
from clicomap.planning import policy_pathways_v2 as v2
from clicomap.planning.pathway_service import assess,validate


def ceiling(pid,amount,start=0,end=1):
    return dict(policy=pid,from_month=start,through_month=end,ceiling_krw=amount,basis='합성 용도 지정 예산 · 현장 사업비 아님')


def two():
    ps=[policy(2,id=pid,name=pid,pool=pid,capex_krw=[10]*2,opex_krw=[0]*2,capacity=[3,0],effects_annual_kg={'one':{'NOx':effect}},life_months=2) for pid,effect in [('a',120.),('b',60.)]]
    return v2.promote(request(2,policies=ps,budget_krw=[30,0],discount_rate=0))


def test_policy_caps_constrain_same_integer_decisions_without_adding_cash():
    r=two();plain=assess(r);r['policy_spend_limits']=[ceiling('a',10),ceiling('b',20)]
    d=assess(r)
    assert plain['orders']['a']==[3,0]
    assert d['orders']=={'a':[1,0],'b':[2,0]}
    assert d['nominal_spend_krw']==30 and d['totals']['NOx']['low_kg']==40
    assert all(t['status']=='pass' for t in d['policy_spend_limits']) and not d['violations']
    assert d['monthly'][0]['budget_krw']==30
    assert sum(sum(v) for v in d['policy_monthly_spend_krw'].values())==d['nominal_spend_krw']
    assert validate(d)==d


def test_caps_do_not_override_total_cash_or_allow_future_borrowing():
    r=two();r['policy_spend_limits']=[ceiling('a',100),ceiling('b',100)];r['budget_krw']=[10,0]
    d=assess(r);assert d['orders']['a']==[1,0] and d['nominal_spend_krw']==10
    r['budget_krw']=[0,30];d=assess(r);assert d['orders']=={'a':[0,0],'b':[0,0]}


def test_fixed_maintenance_survives_idle_duty_and_ends_at_lifetime():
    p=policy(2,orders=[1,0],capex_krw=[10]*2,opex_krw=[5]*2,duty=[0.]*2,life_months=4)
    old=request(2,mode='evaluate',policies=[p],budget_krw=[100,0]);before=deepcopy(old)
    r=v2.promote(old);r['policies'][0]['fixed_opex_krw']=[3]*2;d=assess(r)
    assert old==before and v1.assess(old)['nominal_spend_krw']==10
    assert [m['operation_krw'] for m in d['monthly']]==[3.,3.]
    assert d['nominal_spend_krw']==16 and d['tail_operation_krw']==6
    assert d['totals']['NOx']['low_kg']==0 and not d['violations']
    assert validate(d)==d


def test_optimizer_reserves_fixed_maintenance_in_future_cash_constraints():
    p=policy(2,capex_krw=[10]*2,opex_krw=[0]*2,capacity=[1,0],life_months=2)
    r=v2.promote(request(2,policies=[p],budget_krw=[17,0]));r['policies'][0]['fixed_opex_krw']=[4]*2
    assert assess(r)['orders']['facility']==[0,0]
    r['budget_krw'][0]=18;d=assess(r)
    assert d['orders']['facility']==[1,0] and d['nominal_spend_krw']==18


def test_fixed_maintenance_waits_for_commissioning_but_not_for_effect_lag():
    p=policy(5,orders=[1,0,0,0,0],capex_krw=[10]*5,opex_krw=[4]*5,duty=[0.]*5,lead_months=2,lag_months=2,life_months=2)
    r=v2.promote(request(5,mode='evaluate',policies=[p],budget_krw=[100,0,0,0,0]));r['policies'][0]['fixed_opex_krw']=[3]*5
    d=assess(r)
    assert [m['fixed_operation_krw'] for m in d['monthly']]==[0,0,3,3,0]
    assert all(m['variable_operation_krw']==0 for m in d['monthly']) and d['tail_operation_krw']==0
    assert d['nominal_spend_krw']==16 and d['totals']['NOx']['low_kg']==0


def test_overlapping_spending_windows_are_simultaneous_caps():
    r=two();r['policy_spend_limits']=[ceiling('a',20),ceiling('a',10,0,0)]
    d=assess(r)
    assert d['orders']['a']==[1,0] and d['orders']['b']==[2,0]
    assert all(x['status']=='pass' for x in d['policy_spend_limits'])


def test_existing_asset_maintenance_counts_against_policy_cap_without_recharging_capex():
    p=policy(2,stock=0,capacity=[0,0],orders=[0,0],opex_krw=[0,0],existing=[dict(quantity=1,age_months=0,activity_used=0)])
    r=v2.promote(request(2,mode='evaluate',policies=[p],budget_krw=[100,0]));r['policies'][0]['fixed_opex_krw']=[3]*2;r['policy_spend_limits']=[ceiling('facility',5)]
    d=assess(r)
    assert d['nominal_spend_krw']==6 and all(m['installation_krw']==0 for m in d['monthly'])
    assert d['status']=='specified_plan_violates_constraints'
    assert d['policy_spend_limits'][0]['spend_krw']==6
    assert d['violations'][-1]['kind']=='policy_spend_limit'
    r['mode']='max_reduction';assert assess(r)['status']=='diagnostic_no_feasible_plan'


def test_fiscal_constraints_remain_in_minimum_cost_and_lag_sensitivity():
    from clicomap.planning.pathway_comparison import requests
    r=two();r['mode']='min_cost';r['targets']=[dict(month=1,species='NOx',minimum_kg=40.,kind='cumulative')]
    r['policy_spend_limits']=[ceiling('a',10),ceiling('b',20)]
    d=assess(r);assert d['nominal_spend_krw']==30 and d['targets'][0]['status']=='pass'
    assert requests(r,['zero_lag'])[0]['request']['policy_spend_limits']==r['policy_spend_limits']


def test_future_branch_fixes_past_and_keeps_policy_cap_despite_overall_budget_increase():
    r=v2.promote(request(24));r['policy_spend_limits']=[ceiling('facility',100000,0,23)]
    r['rules']=[dict(at_month=11,from_month=12,indicator='test',operator='lt',threshold=50.,budget_multiplier=2.)]
    r['observations']=[dict(month=11,indicator='test',value=40.,basis='scenario',source='합성 미래 가정')]
    d=assess(r);assert d['monthly'][12]['budget_krw']==200000
    assert d['policy_spend_limits'][0]['spend_krw']<=100000
    r['observations'][0]['value']=80.;other=assess(r)
    assert d['orders']['facility'][:12]==other['orders']['facility'][:12]
    assert other['monthly'][12]['budget_krw']==100000


@pytest.mark.parametrize('change',[lambda r:r['policy_spend_limits'].append(ceiling('missing',10)),lambda r:r['policy_spend_limits'].append(ceiling('a',10,1,0)),lambda r:r['policies'][0].pop('fixed_opex_krw'),lambda r:r['policies'][0].update(fixed_opex_krw=[-1,0])])
def test_invalid_fiscal_input_is_rejected(change):
    r=two();change(r)
    with pytest.raises(ValueError):assess(r)


def test_old_v1_document_is_unchanged_and_v2_detects_fiscal_tampering():
    r=request();old=v1.assess(r);assert assess(r)==old and validate(old)==old
    d=assess(two());d['policy_monthly_spend_krw']['a'][0]+=1
    with pytest.raises(ValueError):validate(d)
