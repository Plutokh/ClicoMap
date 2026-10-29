from copy import deepcopy
import itertools, math
import pytest
from clicomap.planning.feasibility_calendar_policy import assess,validate,unit_response
from inventory_proxy_support import material,request


def base(**overrides):
    return request(mode='feasibility',goal=None,end='2027-10-31',minimum_tonnes={'NOx':.2,'SOx':0},budget_krw=None,**overrides)


def test_conditional_witness_is_neither_a_declared_priority_nor_actual_feasibility():
    d=assess(material(),base());validate(d)
    p=next(p for p in d['candidates'] if p['id']==d['display_plan_id'])
    assert p['quantities']==[0,334] and p['minimum_reductions']['NOx']>=.2
    assert d['request']['goal'] is None and d['request']['budget_krw'] is None and d['best_id'] is None
    assert d['unassessed_actions'] and not d['actual_field_effect_verified'] and not d['actual_eligibility_verified']


def test_unknown_candidate_does_not_prove_infeasibility():
    req=base();req['budget_krw']=1_000_000
    d=assess(material(),req);assert d['status']=='required_effect_unknown' and d['display_plan_id'] is None
    req['policy_focus']='boiler'
    d=assess(material(),req);assert d['status']=='infeasible_with_assessed_bounds' and not d['unassessed_actions']


@pytest.mark.parametrize('cash,mix,targets',list(itertools.product((0,600_000,1_200_000,8_000_000),(False,True),({'NOx':.0001},{'NOx':.0001,'SOx':0}))))
def test_existence_matches_independent_enumeration(cash,mix,targets):
    req=base();req.update(budget_krw=cash,allow_mix=mix,minimum_tonnes=targets,bus_capacity=2,boiler_capacity=3)
    doc=assess(material(),req);unit,_=unit_response(material(),req);actions=unit['actions'];feasible=[]
    for counts in itertools.product(range(3),range(4)):
        if not any(counts) or not mix and all(counts):continue
        if sum(a['public_cost_krw']*n for a,n in zip(actions,counts))>cash:continue
        active=[(a,n) for a,n in zip(actions,counts) if n]
        cases=actions[0]['effects_kg']
        if any(a['effects_kg'][case].get(s) is None for a,n in active for case in cases for s in targets):continue
        if all(min(math.fsum(n*a['effects_kg'][case][s] for a,n in active) for case in cases)>=target*1000-1e-10 for s,target in targets.items()):feasible.append(counts)
    assert bool(doc['feasible_plan_ids'])==bool(feasible)
    for p in doc['candidates']:
        if p['id'] in doc['feasible_plan_ids']:assert tuple(p['quantities']) in feasible


def test_tampering_cannot_be_made_valid_by_resealing():
    from clicomap.planning.documents import fingerprint
    d=assess(material(),base());d['request']['minimum_tonnes']['NOx']=.1
    d.pop('seal');d['seal']=fingerprint(d)
    with pytest.raises(ValueError):validate(d)
