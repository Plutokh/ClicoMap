"""Exact integer execution counts under a declared, finite policy menu.

Effects are kilograms in each named stress scenario, never summed across species.
Unknown required effects disable an action; they are not zero-effect evidence.
"""
import math

import numpy as np
from scipy.optimize import Bounds,LinearConstraint,milp

VERSION='integer_policy_portfolio_v1'


def solve(actions,scenarios,*,budget_krw,primary,minimum_kg=None,pool_caps=None,
          max_policies=None,min_policies=0,allowed=None,minimize_cost=False):
    """Maximize worst declared-scenario effect, then minimize spend and quantities."""
    minimum_kg=minimum_kg or {};pool_caps=pool_caps or {}
    n=len(actions)
    if not 1<=n<=12 or len({a['id'] for a in actions})!=n or not scenarios or len(set(scenarios))!=len(scenarios):
        raise ValueError('정책 후보·시나리오 식별자를 확인하세요.')
    if type(budget_krw) not in (int,float) or not math.isfinite(budget_krw) or budget_krw<0:
        raise ValueError('공공지원 예산을 확인하세요.')
    if not 0<=min_policies<=(max_policies if max_policies is not None else n)<=n:
        raise ValueError('동시에 실행할 정책 수를 확인하세요.')
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in minimum_kg.values()):
        raise ValueError('물질별 최소 순감축 목표를 확인하세요.')
    needed=set(minimum_kg)|{primary};cost=[];caps=[];excluded=[]
    for a in actions:
        cap=a['capacity'];price=a['public_cost_krw']
        if type(cap) is not int or not 0<=cap<=1_000_000 or type(price) is not int or price<=0:
            raise ValueError('정수 실행 상한과 양의 원화 지원단가가 필요합니다.')
        if set(a['effects_kg'])!=set(scenarios):raise ValueError('모든 후보에 같은 시나리오가 필요합니다.')
        missing=[]
        for case in scenarios:
            for species,value in a['effects_kg'][case].items():
                if value is not None and (type(value) not in (int,float) or not math.isfinite(value)):
                    raise ValueError('물질별 유한한 효과 또는 근거 미확보 상태가 필요합니다.')
            missing.extend(s for s in needed if a['effects_kg'][case].get(s) is None)
        if missing:
            excluded.append(dict(id=a['id'],reason='목적/제약 물질 효과 미확보',species=sorted(set(missing))))
            cap=0
        if allowed is not None and a['id'] not in allowed:cap=0
        caps.append(cap);cost.append(price/1e6)
    if any(type(v) is not int or v<0 for v in pool_caps.values()):raise ValueError('중복 대상군의 상한을 확인하세요.')
    # x: integer quantities, y: active-policy binaries, z: worst-case primary kg.
    size=2*n+1;rows=[];lo=[];hi=[]
    def constraint(coeff,lower=-np.inf,upper=np.inf):
        rows.append(coeff);lo.append(lower);hi.append(upper)
    def vector():return np.zeros(size)
    v=vector();v[:n]=cost;constraint(v,upper=budget_krw/1e6)
    for i,cap in enumerate(caps):
        v=vector();v[i]=1;v[n+i]=-cap;constraint(v,upper=0)
        v=vector();v[i]=1;v[n+i]=-1;constraint(v,lower=0)
    v=vector();v[n:2*n]=1
    constraint(v,lower=min_policies,upper=n if max_policies is None else max_policies)
    for pool,cap in sorted(pool_caps.items()):
        v=vector();v[:n]=[int(a.get('pool')==pool) for a in actions];constraint(v,upper=cap)
    for case in scenarios:
        v=vector();v[-1]=1
        v[:n]=[-(a['effects_kg'][case].get(primary) or 0) for a in actions]
        constraint(v,upper=0)
        for species,target in minimum_kg.items():
            v=vector();v[:n]=[a['effects_kg'][case].get(species) or 0 for a in actions]
            constraint(v,lower=target)
    bound=math.fsum(max(abs(a['effects_kg'][s].get(primary) or 0) for s in scenarios)*cap for a,cap in zip(actions,caps))
    bounds=Bounds([0.]*(2*n)+[-bound-1],[*caps,*[1 if c else 0 for c in caps],bound+1])
    integers=np.array([1]*(2*n)+[0])
    def run(c):
        outcome=milp(c=c,integrality=integers,bounds=bounds,
            constraints=LinearConstraint(np.array(rows),np.array(lo),np.array(hi)),
            options=dict(mip_rel_gap=0.,time_limit=20.))
        if outcome.status==2:return None
        if outcome.status!=0:raise ValueError('정책 조합 탐색의 최적 종료를 확인하지 못했습니다. 규모·조건을 줄여 다시 검토하세요.')
        return outcome
    objective=vector();objective[:n]=cost if minimize_cost else [0]*n
    if not minimize_cost:objective[-1]=-1
    first=run(objective)
    if first is None:return dict(feasible=False,quantities=None,excluded=excluded)
    if minimize_cost:
        v=vector();v[:n]=cost;constraint(v,upper=float(np.dot(cost,first.x[:n]))+1e-9)
        c=vector();c[-1]=-1
        second=run(c)
    else:
        v=vector();v[-1]=1;constraint(v,lower=float(first.x[-1])-max(1e-9,abs(first.x[-1])*1e-10))
        c=vector();c[:n]=cost
        second=run(c)
    if second is None:raise ValueError('정책 조합의 후속 비용 검증이 성립하지 않았습니다.')
    v=vector();v[:n]=cost;constraint(v,upper=float(np.dot(cost,second.x[:n]))+1e-9)
    if minimize_cost:
        v=vector();v[-1]=1;constraint(v,lower=float(second.x[-1])-max(1e-9,abs(second.x[-1])*1e-10))
    c=vector();c[:n]=[1+(i+1)/(n+1) for i in range(n)]
    last=run(c)
    if last is None:raise ValueError('정책 조합의 정수 실행량을 확인하지 못했습니다.')
    quantities=[int(round(v)) for v in last.x[:n]]
    if any(abs(raw-q)>1e-5 or not 0<=q<=cap for raw,q,cap in zip(last.x[:n],quantities,caps)):
        raise ValueError('정책 대수의 정수·상한 검증이 실패했습니다.')
    actual_cost=sum(q*a['public_cost_krw'] for q,a in zip(quantities,actions))
    if actual_cost>budget_krw+0.01:raise ValueError('정수화 후 예산을 초과했습니다.')
    for pool,cap in pool_caps.items():
        if sum(q for q,a in zip(quantities,actions) if a.get('pool')==pool)>cap:raise ValueError('같은 대상군의 실행량이 중복됐습니다.')
    effects={}
    for case in scenarios:
        effects[case]={}
        species=set().union(*(a['effects_kg'][case] for a in actions))
        for s in sorted(species):
            used=[(q,a['effects_kg'][case].get(s)) for q,a in zip(quantities,actions) if q]
            effects[case][s]=None if any(value is None for _,value in used) else math.fsum(q*value for q,value in used)
        for species,target in minimum_kg.items():
            value=effects[case][species]
            if value is None or value<target-max(1e-8,abs(target)*1e-9):raise ValueError('정수화 후 물질별 목표를 만족하지 않습니다.')
    worst=min(effects[s][primary] for s in scenarios)
    return dict(feasible=True,quantities=quantities,public_cost_krw=actual_cost,
        effects_kg=effects,worst_primary_kg=worst,active_policies=sum(q>0 for q in quantities),
        excluded=excluded,solver='scipy.optimize.milp/HiGHS',optimal_within_declared_menu=True)
