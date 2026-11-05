"""Minimum support has no invented fiscal cap; independent enumeration checks."""
import json
import math
import random
import pytest
from clicomap.planning.support_requirements_optimizer import requirements
from clicomap.planning.support_requirements import assess,validate
from clicomap.planning.documents import fingerprint
from portfolio_support import resources,request


def target(**updates):
    return request(mode='min_cost',minimum_tonnes={'NOx':.1},budget_krw=None,bus_capacity=None,boiler_capacity=None)|updates


def test_optional_budget_and_explicit_shortfall_are_distinct_from_minimum_requirement():
    material=resources()['portfolio'];doc=assess(material,target())
    selected=next(p for p in doc['candidates'] if p['id']==doc['best_id'])
    assert doc['request']['budget_krw'] is None and selected['budget_limit_pass'] is None
    assert selected['minimum_reductions']['NOx']>=.1 and selected['public_cost_krw']>0
    assert all(a['capacity'] is None and not a['eligibility_verified'] for a in doc['unit_response']['actions'])
    limited=assess(material,target(budget_krw=1))
    p=next(p for p in limited['candidates'] if p['id']==limited['best_id'])
    assert p['quantities']==selected['quantities'] and p['public_cost_krw']==selected['public_cost_krw']
    assert p['budget_limit_pass'] is False and limited['budget_gap_krw']==p['public_cost_krw']-1
    assert validate(json.loads(json.dumps(doc)))==doc


def test_a_large_pm_target_is_not_declared_impossible_under_an_arbitrary_default_budget():
    doc=assess(resources()['portfolio'],target(region='31140',region_name='울산광역시 남구',start='2026-10-29',years=1,goal='PM2.5',minimum_tonnes={'PM2.5':1.}))
    p=next(p for p in doc['candidates'] if p['id']==doc['best_id'])
    assert p['minimum_reductions']['PM2.5']>=1 and p['public_cost_krw']>100_000_000
    assert doc['request']['budget_krw'] is None and p['inventory_verified'] is False
    assert any('2005-06' in c for c in doc['conditions'])
    bounded=assess(resources()['portfolio'],doc['request']|{'bus_capacity':1,'boiler_capacity':0})
    assert bounded['best_id'] is None and bounded['status']=='infeasible_with_declared_bounds'


def test_unknown_required_species_stays_unknown_even_for_zero_nonincrease_target():
    doc=assess(resources()['portfolio'],target(minimum_tonnes={'NOx':.1,'SOx':0.}))
    assert doc['best_id'] is None and doc['status']=='required_effect_unknown'
    assert doc['solver_outcome']['excluded'] and not doc['solver_outcome']['complete_menu_optimal']


def test_zero_targets_allow_a_no_action_baseline_without_claiming_zero_total_emissions():
    doc=assess(resources()['portfolio'],target(minimum_tonnes={'NOx':0.,'SOx':0.}))
    p=next(p for p in doc['candidates'] if p['id']==doc['best_id'])
    assert p['kind']=='baseline' and p['public_cost_krw']==0 and not p['physical_effect_validated']


def test_recomputed_accidental_change_seal_does_not_legitimize_an_edited_requirement():
    doc=assess(resources()['portfolio'],target())
    doc['candidates'][0]['public_cost_krw']+=1
    doc['seal']=fingerprint({k:v for k,v in doc.items() if k!='seal'})
    with pytest.raises(ValueError,match='재계산'):validate(doc)


def action(i,price,cap,nox,pm):
    return dict(id=str(i),pool=str(i),public_cost_krw=price,capacity=cap,
        effects_kg={'one':{'NOx':nox,'PM2.5':pm},'two':{'NOx':nox*1.1,'PM2.5':pm*1.2}})


def test_random_small_signed_multispecies_models_match_independent_exhaustive_enumeration():
    rng=random.Random(53)
    for i in range(80):
        actions=[action(k,rng.randint(1,20)*100,rng.randint(0,8),rng.randint(-4,10),rng.randint(-3,8)) for k in range(2)]
        minima={'NOx':rng.randint(1,18),'PM2.5':rng.randint(0,10)};mixed=bool(i%2)
        found=requirements(actions,['one','two'],primary='NOx',minimum_kg=minima,allow_mix=mixed)['best']
        costs=[]
        for a in range(actions[0]['capacity']+1):
            for b in range(actions[1]['capacity']+1):
                if not mixed and a*b:continue
                if all(math.fsum(n*row['effects_kg'][case][s] for n,row in zip((a,b),actions))>=target-1e-10 for case in ('one','two') for s,target in minima.items()):
                    costs.append(sum(n*row['public_cost_krw'] for n,row in zip((a,b),actions)))
        assert (found['public_cost_krw'] if found else None)==min(costs,default=None)


def test_overlapping_pools_are_not_added_without_an_overlap_model():
    actions=[action(i,100,None,2,1) for i in range(2)];actions[1]['pool']=actions[0]['pool']
    with pytest.raises(ValueError,match='Overlapping'):requirements(actions,['one','two'],primary='NOx',minimum_kg={'NOx':100})
