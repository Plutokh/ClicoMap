"""Independent integer enumeration and public-data numeric boundary checks."""
from copy import deepcopy
from itertools import product
import math
import random
from types import SimpleNamespace

import pytest

from clicomap.planning import portfolio_optimizer as optimizer
from clicomap.planning.portfolio_optimizer import solve
from clicomap.planning.portfolio_units import build
from clicomap.data_access.policy_portfolio import load_portfolio
from portfolio_support import request


def oracle(actions,cases,*,budget,primary='NOx',minimum=None,pools=None,max_policies=None,min_policies=0,allowed=None,min_cost=False,spend_floor=0):
    minimum=minimum or {};pools=pools or {};needed={primary,*minimum}
    feasible=[];n=len(actions)
    for q in product(*(range(a['capacity']+1) for a in actions)):
        used=[a for a,value in zip(actions,q) if value]
        cost=sum(value*a['public_cost_krw'] for a,value in zip(actions,q))
        if not spend_floor<=cost<=budget or not min_policies<=len(used)<=(n if max_policies is None else max_policies):continue
        if allowed is not None and any(a['id'] not in allowed for a in used):continue
        if any(sum(value for a,value in zip(actions,q) if a.get('pool')==pool)>cap for pool,cap in pools.items()):continue
        if any(a['effects_kg'][case].get(s) is None for a in used for case in cases for s in needed):continue
        effects={case:{s:math.fsum(value*a['effects_kg'][case][s] for a,value in zip(actions,q) if value) for s in needed} for case in cases}
        if any(effects[case][s]<target for case in cases for s,target in minimum.items()):continue
        worst=min(effects[case][primary] for case in cases)
        tie=sum(value*(n+i+2) for i,value in enumerate(q))
        key=(cost,-worst,tie) if min_cost else (-worst,cost,tie)
        feasible.append((key,q,cost,worst))
    return min(feasible,key=lambda row:row[0]) if feasible else None


def compare(actions,cases,*,budget,primary='NOx',minimum=None,pools=None,max_policies=None,min_policies=0,allowed=None,min_cost=False,spend_floor=0):
    expected=oracle(actions,cases,budget=budget,primary=primary,minimum=minimum,pools=pools,max_policies=max_policies,min_policies=min_policies,allowed=allowed,min_cost=min_cost,spend_floor=spend_floor)
    actual=solve(actions,cases,budget_krw=budget,primary=primary,minimum_kg=minimum,pool_caps=pools,max_policies=max_policies,min_policies=min_policies,allowed=allowed,minimize_cost=min_cost,minimum_spend_krw=spend_floor)
    assert actual['feasible']==(expected is not None)
    if expected:
        assert actual['public_cost_krw']==expected[2]
        # Exact same selected terms should give same fsummed physical score.
        assert actual['worst_primary_kg']==expected[3]
        n=len(actions)
        assert sum(value*(n+i+2) for i,value in enumerate(actual['quantities']))==expected[0][2]
        assert spend_floor<=actual['public_cost_krw']<=budget
        for case in cases:
            for s,target in (minimum or {}).items():assert actual['effects_kg'][case][s]>=target
    return actual


@pytest.mark.parametrize(('minimum','maximum','total'),[(200,200,200),(201,220,220),(201,219,None),(221,220,None)])
def test_spending_floor_uses_exact_integer_price_grid(minimum,maximum,total):
    actions=[dict(id='a',capacity=4,public_cost_krw=100,effects_kg={'base':{'NOx':10}}),
             dict(id='b',capacity=4,public_cost_krw=60,effects_kg={'base':{'NOx':4}})]
    actual=compare(actions,['base'],budget=maximum,spend_floor=minimum,min_cost=True)
    assert actual.get('public_cost_krw')==total


@pytest.mark.parametrize('scale',[1e-12,1e-6,1.,1e6])
def test_fractional_signed_scaled_responses_match_enumeration(scale):
    rng=random.Random(5151)
    for i in range(24):
        actions=[dict(id=str(a),capacity=rng.randint(1,4),pool='shared' if a<2 else 'other',
            public_cost_krw=rng.randint(1,9),effects_kg={c:dict(NOx=rng.randint(-2,12)*scale/8,
                PM=rng.randint(-5,9)*scale/8,NH3=None) for c in ('a','b')}) for a in range(3)]
        compare(actions,['a','b'],budget=rng.randint(0,40),minimum={'PM':rng.randint(0,6)*scale/8},
            pools={'shared':4},max_policies=1 if i%3==0 else 3,min_cost=bool(i%2))


@pytest.fixture(scope='module')
def public_units():
    return build(load_portfolio()['catalog'],request())


@pytest.mark.parametrize('budget',[0,599_999,600_000,1_000_000,15_774_999,15_775_000,16_000_000,
    20_000_000,30_000_000,40_000_000,49_725_000,50_000_000,60_000_000,80_000_000,83_324_999,83_325_000,100_000_000])
@pytest.mark.parametrize('mode',['NOx','PM2.5','minimum_cost','no_pm_increase'])
def test_public_gangnam_budget_sweep_matches_integer_oracle(public_units,budget,mode):
    compare(public_units['actions'],[c['id'] for c in public_units['scenarios']],budget=budget,
        primary='PM2.5' if mode=='PM2.5' else 'NOx',minimum={'NOx':100.} if mode=='minimum_cost' else {'PM2.5':0.} if mode=='no_pm_increase' else {},
        min_cost=mode=='minimum_cost')


def test_solver_auxiliary_z_residual_never_becomes_lexicographic_physical_anchor(public_units,monkeypatch):
    original=optimizer.milp;calls=[]
    def residual(**kwargs):
        result=original(**kwargs);calls.append(result.status)
        if len(calls)==1:
            assert result.status==0
            result.x[-1]+=1e-4
            result.x[0]+=1e-8  # solver-integral within tolerance, not extra quantity
        return result
    monkeypatch.setattr(optimizer,'milp',residual)
    result=compare(public_units['actions'],[c['id'] for c in public_units['scenarios']],budget=50_000_000)
    assert result['quantities']==[3,4] and result['public_cost_krw']==49_725_000


def test_previous_public_outputs_zero_and_tradeoff_anchors_are_preserved(public_units):
    actions=public_units['actions'];cases=[c['id'] for c in public_units['scenarios']]
    assert solve(actions,cases,budget_krw=100_000_000,primary='NOx')['quantities']==[3,60]
    assert solve(actions,cases,budget_krw=1_000_000,primary='NOx')['quantities']==[0,1]
    assert solve(actions,cases,budget_krw=1_000_000,primary='PM2.5')['quantities']==[0,0]
    assert solve(actions,cases,budget_krw=100_000_000,primary='PM2.5')['quantities']==[3,0]
    zero=deepcopy(actions)
    for action in zero:action['capacity']=0
    assert solve(zero,cases,budget_krw=100_000_000,primary='NOx')['quantities']==[0,0]


def test_unknown_effect_exclusion_integer_currency_and_deterministic_ties():
    actions=[dict(id=str(i),capacity=3,pool='shared',public_cost_krw=7,effects_kg={'s':dict(NOx=.125,PM=None)}) for i in range(2)]
    assert solve(actions,['s'],budget_krw=6.999,primary='NOx')['quantities']==[0,0]
    outputs=[compare(actions,['s'],budget=35,pools={'shared':3})['quantities'] for _ in range(5)]
    assert outputs==[outputs[0]]*5 and outputs[0]==[3,0]
    missing=solve(actions,['s'],budget_krw=35,primary='NOx',minimum_kg={'PM':0.})
    assert missing['quantities']==[0,0] and len(missing['excluded'])==2
    assert not solve(actions,['s'],budget_krw=35,primary='NOx',minimum_kg={'PM':.01})['feasible']


def test_tiny_supported_target_is_not_swallowed_by_fixed_absolute_tolerance():
    actions=[dict(id='a',capacity=2,public_cost_krw=1,effects_kg={'s':dict(NOx=1e-12)})]
    result=compare(actions,['s'],budget=2,minimum={'NOx':1.5e-12},min_cost=True)
    assert result['quantities']==[2]


def test_presolve_infeasibility_is_retried_but_timeout_is_not_reported_as_optimal(public_units,monkeypatch):
    original=optimizer.milp;calls=[]
    def transient(**kwargs):
        calls.append(kwargs['options']['presolve'])
        if len(calls)==2:return SimpleNamespace(status=2,x=None)
        return original(**kwargs)
    monkeypatch.setattr(optimizer,'milp',transient)
    result=solve(public_units['actions'],[c['id'] for c in public_units['scenarios']],budget_krw=50_000_000,primary='NOx')
    assert result['quantities']==[3,4] and False in calls
    monkeypatch.setattr(optimizer,'milp',lambda **kwargs:SimpleNamespace(status=1,x=None))
    with pytest.raises(ValueError,match='최적 종료'):solve(public_units['actions'],[c['id'] for c in public_units['scenarios']],budget_krw=50_000_000,primary='NOx')
