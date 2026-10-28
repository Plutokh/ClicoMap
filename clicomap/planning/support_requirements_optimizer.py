"""Exact minimum support without a user-invented budget ceiling.

Select a policy subset, solve integer quantity requirements with optional actual
capacity bounds, then use the resulting feasible cost as a computational bound
for the existing independently checked lexicographic optimizer. An unbounded
mathematical quantity is never an assertion of eligible stock in a municipality.
"""
from copy import deepcopy
from itertools import combinations
import math
import numpy as np
from scipy.optimize import Bounds,LinearConstraint,milp
from clicomap.planning.portfolio_optimizer import solve,_NATIVE_MILP_LOCK

VERSION='support_requirements_integer_v1'


def requirements(actions,cases,*,primary,minimum_kg,allow_mix=True,budget_limit=None):
    if not 1<=len(actions)<=4 or not minimum_kg:raise ValueError('Explicit policy menu and targets required')
    if not cases or len(set(cases))!=len(cases) or len({a['id'] for a in actions})!=len(actions):raise ValueError('Unique scenarios and policy IDs required')
    if type(allow_mix) is not bool:raise ValueError('Explicit mix permission required')
    if budget_limit is not None and (type(budget_limit) is not int or budget_limit<0):raise ValueError('Budget limit must be integer KRW or None')
    if len({a['pool'] for a in actions})!=len(actions):raise ValueError('Overlapping target pools need an explicit overlap model')
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in minimum_kg.values()):raise ValueError('Finite nonnegative targets required')
    needed={primary,*minimum_kg};eligible=[];excluded=[]
    for i,a in enumerate(actions):
        if set(a['effects_kg'])!=set(cases):raise ValueError('All policies require the same scenario set')
        if type(a['public_cost_krw']) is not int or a['public_cost_krw']<=0:raise ValueError('Positive integer prices required')
        if a['capacity'] is not None and (type(a['capacity']) is not int or a['capacity']<0):raise ValueError('Actual capacity or explicit None required')
        if a['capacity']==0:continue
        if any(a['effects_kg'][c].get(s) is None for c in cases for s in needed):
            excluded.append(dict(id=a['id'],reason='required_effect_unknown'));continue
        if any(not math.isfinite(a['effects_kg'][c][s]) for c in cases for s in needed):raise ValueError('Finite per-unit responses required')
        eligible.append(i)
    trials=[]
    for size in range(1,(len(eligible) if allow_mix else min(1,len(eligible)))+1):
        for subset in combinations(eligible,size):
            chosen=[actions[i] for i in subset];prices=[a['public_cost_krw'] for a in chosen]
            gcd=math.gcd(*prices);matrix=[];lower=[]
            for case in cases:
                for species,target in minimum_kg.items():
                    values=[a['effects_kg'][case][species] for a in chosen]
                    scale=min((abs(v) for v in values if v),default=1.)
                    matrix.append([v/scale for v in values]);lower.append(target/scale)
            upper=[np.inf if a['capacity'] is None else a['capacity'] for a in chosen]
            candidate=None
            for presolve in (True,False):
                with _NATIVE_MILP_LOCK:
                    outcome=milp(c=np.array(prices,dtype=float)/gcd,integrality=np.ones(size),
                        bounds=Bounds(np.ones(size),upper),
                        constraints=LinearConstraint(np.array(matrix),lower,np.full(len(lower),np.inf)),
                        options=dict(mip_rel_gap=0.,time_limit=20.,presolve=presolve))
                if outcome.status==2:
                    if presolve:continue
                    break
                if outcome.status!=0:raise ValueError('Optimal termination not established')
                q=[int(round(v)) for v in outcome.x]
                if any(abs(v-n)>1e-5 or n<1 or n>cap for v,n,cap in zip(outcome.x,q,upper)):
                    if presolve:continue
                    raise ValueError('Integer bounds failed')
                good=all(math.fsum(n*a['effects_kg'][c][s] for n,a in zip(q,chosen))>=target-64*math.ulp(max(abs(target),abs(math.fsum(n*a['effects_kg'][c][s] for n,a in zip(q,chosen)))))
                    for c in cases for s,target in minimum_kg.items())
                if not good:
                    if presolve:continue
                    raise ValueError('Target postverification failed')
                candidate=sum(n*p for n,p in zip(q,prices));break
            if candidate is None:
                trials.append(dict(subset=list(subset),feasible=False));continue
            bounded=deepcopy(actions)
            for i,a in enumerate(bounded):
                cap=candidate//a['public_cost_krw']
                a['capacity']=0 if i not in subset else cap if a['capacity'] is None else min(cap,a['capacity'])
            result=solve(bounded,cases,budget_krw=candidate,primary=primary,minimum_kg=minimum_kg,
                allowed={a['id'] for a in chosen},max_policies=size,min_policies=size,minimize_cost=True)
            if not result['feasible']:raise ValueError('Independent feasible-cost replay failed')
            result.update(subset=list(subset),computational_cost_bound_krw=candidate,
                inventory_verified=False,budget_limit_pass=None if budget_limit is None else result['public_cost_krw']<=budget_limit)
            trials.append(result)
    feasible=[t for t in trials if t['feasible']]
    if not any(minimum_kg.values()):
        feasible.append(dict(feasible=True,quantities=[0]*len(actions),public_cost_krw=0,worst_primary_kg=0.,
            inventory_verified=False,budget_limit_pass=None if budget_limit is None else True))
    selected=min(feasible,key=lambda t:(t['public_cost_krw'],-t['worst_primary_kg'],sum(t['quantities']),t['quantities']),default=None)
    return dict(best=selected,trials=trials,excluded=excluded,
        scope='minimum design support within assessed menu, not verified municipal stock',budget_limit_krw=budget_limit,
        complete_menu_optimal=not excluded,version=VERSION)
