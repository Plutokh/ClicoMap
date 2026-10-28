"""Weighted integer policies checked against an independent exhaustive oracle."""
from itertools import product
import random
import pytest
from clicomap.planning.resource_policy_optimizer import solve
from clicomap.planning import resource_policy_optimizer,portfolio_optimizer


def samples():
    rng=random.Random(5344);out=[]
    for i in range(160):
        n=rng.randrange(2,5);cases=['a','b','c'];targets={'NOx':rng.randrange(0,7),'PM2.5':rng.randrange(0,4)}
        actions=[dict(id='p'+str(j),pool='pool'+str(j),capacity=rng.randrange(0,6),public_cost_krw=rng.choice([3,7,11,16]),
            effects_kg={case:dict(NOx=rng.randrange(-3,9),**{'PM2.5':rng.randrange(-3,6)}) for case in cases}) for j in range(n)]
        resources=[dict(id='fund'+str(j),unit='KRW',coefficients=[rng.choice([None,0,1,3,7,9]) for _ in range(n)],upper=rng.randrange(0,50)) for j in range(rng.randrange(1,4))]
        out.append((actions,cases,targets,resources,rng.randrange(0,90),rng.randrange(1,n+1),bool(i%2)))
    return out


@pytest.mark.parametrize('sample',samples(),ids=[str(i) for i in range(160)])
def test_independent_enumeration_of_signed_multispecies_effects_and_separate_resources(sample):
    actions,cases,targets,resources,budget,max_policies,min_cost=sample;feasible=[]
    for q in product(*(range(a['capacity']+1) for a in actions)):
        if sum(v>0 for v in q)>max_policies:continue
        cost=sum(v*a['public_cost_krw'] for v,a in zip(q,actions))
        if cost>budget:continue
        if any(any(v and c is None for v,c in zip(q,r['coefficients'])) or sum(v*(c or 0) for v,c in zip(q,r['coefficients']))>r['upper'] for r in resources):continue
        totals={case:{s:sum(v*a['effects_kg'][case][s] for v,a in zip(q,actions)) for s in targets} for case in cases}
        if any(totals[case][s]<minimum for case in cases for s,minimum in targets.items()):continue
        feasible.append((cost,min(totals[case]['NOx'] for case in cases),q))
    out=solve(actions,cases,budget_krw=budget,primary='NOx',minimum_kg=targets,max_policies=max_policies,minimize_cost=min_cost,resource_limits=resources)
    assert out['feasible']==bool(feasible)
    if feasible:
        expected=min(feasible,key=lambda v:(v[0],-v[1])) if min_cost else min(feasible,key=lambda v:(-v[1],v[0]))
        assert (out['public_cost_krw'],out['worst_primary_kg'])==expected[:2]
        assert all(row['amount']<=row['upper'] for row in out['resource_ledger'])


def action():return dict(id='one',capacity=10,public_cost_krw=600_000,effects_kg={'case':{'NOx':1}})


def test_one_won_resource_boundary_and_unknown_coefficient_are_not_rounded_or_filled():
    limit=dict(id='fund',unit='KRW',coefficients=[600_000],upper=1_799_999)
    assert solve([action()],['case'],budget_krw=6_000_000,primary='NOx',resource_limits=[limit])['quantities']==[2]
    out=solve([action()],['case'],budget_krw=6_000_000,primary='NOx',resource_limits=[limit|dict(coefficients=[None])])
    assert out['quantities']==[0] and not out['complete_menu_optimal']


def test_native_milp_lock_is_shared_with_older_records_and_resource_identifiers_are_bounded():
    assert resource_policy_optimizer._NATIVE_MILP_LOCK is portfolio_optimizer._NATIVE_MILP_LOCK
    for id in ('a'*81,'<untrusted>',''):
        with pytest.raises(ValueError):solve([action()],['case'],budget_krw=1_000_000,primary='NOx',resource_limits=[dict(id=id,unit='KRW',coefficients=[1],upper=1)])
