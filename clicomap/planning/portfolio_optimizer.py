"""Exact integer execution counts under a declared, finite policy menu.

Effects are kilograms in each named stress scenario, never summed across species.
Unknown required effects disable an action; they are not zero-effect evidence.
"""
import math

import numpy as np
from scipy.optimize import Bounds,LinearConstraint,milp

from .native_milp import NATIVE_MILP_LOCK as _NATIVE_MILP_LOCK, run_milp

VERSION='integer_policy_portfolio_v1'
MAX_ACTIONS = 96  # 47 routes, including alternative execution methods and local projects


def solve(actions,scenarios,*,budget_krw,primary,minimum_kg=None,pool_caps=None,
          max_policies=None,min_policies=0,allowed=None,minimize_cost=False,minimum_quantities=None,
          resource_caps=None,resource_floors=None,allow_free=False,minimum_spend_krw=0):
    """Maximize worst declared-scenario effect, then minimize spend and quantities."""
    minimum_kg=minimum_kg or {};pool_caps=pool_caps or {};minimum_quantities=minimum_quantities or {}
    n=len(actions)
    if not 1<=n<=MAX_ACTIONS or len({a['id'] for a in actions})!=n or not scenarios or len(set(scenarios))!=len(scenarios):
        raise ValueError('정책 후보·시나리오 식별자를 확인하세요.')
    if type(budget_krw) not in (int,float) or not math.isfinite(budget_krw) or budget_krw<0:
        raise ValueError('공공지원 예산을 확인하세요.')
    if type(minimum_spend_krw) is not int or minimum_spend_krw<0:
        raise ValueError('최소 지출액을 원 단위로 확인하세요.')
    if not 0<=min_policies<=(max_policies if max_policies is not None else n)<=n:
        raise ValueError('동시에 실행할 정책 수를 확인하세요.')
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in minimum_kg.values()):
        raise ValueError('물질별 최소 순감축 목표를 확인하세요.')
    if set(minimum_quantities)-{a['id'] for a in actions} or any(type(v) is not int or v<0 for v in minimum_quantities.values()):
        raise ValueError('반드시 포함할 후보와 최소 실행량을 확인하세요.')
    needed=set(minimum_kg)|{primary};prices=[];caps=[];excluded=[]
    for a in actions:
        cap=a['capacity'];price=a['public_cost_krw']
        if type(cap) is not int or not 0<=cap<=1_000_000 or type(price) is not int or price<(0 if allow_free else 1):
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
        caps.append(cap);prices.append(price)
    if any(type(v) is not int or v<0 for v in pool_caps.values()):raise ValueError('중복 대상군의 상한을 확인하세요.')
    resource_rows=[]
    action_ids={a['id'] for a in actions}
    for cap,weights in (resource_caps or {}).values():
        if (type(cap) is not int or cap<0 or set(weights)-action_ids or
                any(type(value) is not int or value<0 for value in weights.values())):
            raise ValueError('공동 자원 한도와 실행 단위당 사용량을 확인하세요.')
        coeff=[weights.get(a['id'],0) for a in actions]
        divisor=math.gcd(*coeff) or 1
        resource_rows.append(([value//divisor for value in coeff],-math.inf,cap//divisor))
    for minimum,weights in (resource_floors or {}).values():
        if type(minimum) is not int or set(weights)-action_ids or any(type(value) is not int for value in weights.values()):
            raise ValueError('공동 자원의 최소 기준과 단위당 기여량을 확인하세요.')
        coeff=[weights.get(a['id'],0) for a in actions]
        divisor=math.gcd(*coeff) or 1
        resource_rows.append(([value//divisor for value in coeff],-(-minimum//divisor),math.inf))
    floors=[minimum_quantities.get(a['id'],0) for a in actions]
    if minimum_spend_krw>budget_krw or any(low>cap for low,cap in zip(floors,caps)):
        return dict(feasible=False,quantities=None,excluded=excluded)
    # Integer money and per-species physical units prevent a fixed 1e6 scale
    # from swallowing small effects or a one-won budget boundary.
    cost_unit=math.gcd(*prices) or 1;cost=[price//cost_unit for price in prices]
    scaled_min=-(-minimum_spend_krw//cost_unit)
    scaled_max=budget_krw//cost_unit
    if scaled_min>scaled_max:
        return dict(feasible=False,quantities=None,excluded=excluded)
    scales={s:min((abs(a['effects_kg'][case].get(s) or 0) for a,cap in zip(actions,caps) if cap
        for case in scenarios if a['effects_kg'][case].get(s)),default=1.) for s in needed}
    def roundoff(*values):
        return 64*math.ulp(max((abs(v) for v in values),default=0.))
    def quantities_of(outcome):
        q=[int(round(value)) for value in outcome.x[:n]]
        if any(abs(raw-value)>1e-5 or not floor<=value<=cap for raw,value,floor,cap in zip(outcome.x[:n],q,floors,caps)):
            raise ValueError('정책 대수의 정수·상한 검증이 실패했습니다.')
        if not minimum_spend_krw<=sum(value*price for value,price in zip(q,prices))<=budget_krw:
            raise ValueError('정수화 후 지출 범위를 벗어났습니다.')
        if not min_policies<=sum(value>0 for value in q)<=(n if max_policies is None else max_policies):
            raise ValueError('정수화 후 동시 실행 정책 수가 맞지 않습니다.')
        for pool,cap in pool_caps.items():
            if sum(value for value,a in zip(q,actions) if a.get('pool')==pool)>cap:
                raise ValueError('같은 대상군의 실행량이 중복됐습니다.')
        for coeff,lower,upper in resource_rows:
            if not lower<=sum(value*weight for value,weight in zip(q,coeff,strict=True))<=upper:
                raise ValueError('정수화 후 공동 자원 기준과 맞지 않습니다.')
        for case in scenarios:
            for species,target in minimum_kg.items():
                value=math.fsum(value*(a['effects_kg'][case].get(species) or 0) for value,a in zip(q,actions))
                if value<target-roundoff(value,target):raise ValueError('정수화 후 물질별 목표를 만족하지 않습니다.')
        return q
    def score(q):
        return min(math.fsum(value*(a['effects_kg'][case].get(primary) or 0) for value,a in zip(q,actions)) for case in scenarios)
    def money(q):return sum(value*price for value,price in zip(q,prices))
    # x: integer quantities, y: active-policy binaries, z: worst-case primary kg.
    size=2*n+1;rows=[];lo=[];hi=[]
    def constraint(coeff,lower=-np.inf,upper=np.inf):
        rows.append(coeff);lo.append(lower);hi.append(upper)
    def vector():return np.zeros(size)
    v=vector();v[:n]=cost;constraint(v,lower=scaled_min or -np.inf,upper=scaled_max)
    for i,cap in enumerate(caps):
        v=vector();v[i]=1;v[n+i]=-cap;constraint(v,upper=0)
        v=vector();v[i]=1;v[n+i]=-1;constraint(v,lower=0)
    v=vector();v[n:2*n]=1
    constraint(v,lower=min_policies,upper=n if max_policies is None else max_policies)
    for pool,cap in sorted(pool_caps.items()):
        v=vector();v[:n]=[int(a.get('pool')==pool) for a in actions];constraint(v,upper=cap)
    for coeff,lower,upper in resource_rows:
        v=vector();v[:n]=coeff;constraint(v,lower=lower,upper=upper)
    for case in scenarios:
        v=vector();v[-1]=1
        v[:n]=[-(a['effects_kg'][case].get(primary) or 0)/scales[primary] for a in actions]
        constraint(v,upper=0)
        for species,target in minimum_kg.items():
            v=vector();v[:n]=[(a['effects_kg'][case].get(species) or 0)/scales[species] for a in actions]
            constraint(v,lower=target/scales[species])
    bound=math.fsum(max(abs(a['effects_kg'][s].get(primary) or 0)/scales[primary] for s in scenarios)*cap for a,cap in zip(actions,caps))
    if not math.isfinite(bound):raise ValueError('물질별 효과의 수치 범위를 줄여 다시 검토하세요.')
    bounds=Bounds([*floors,*[0.]*n,-bound-1],[*caps,*[1 if c else 0 for c in caps],bound+1])
    integers=np.array([1]*(2*n)+[0])
    def run(c):
        for presolve in (True,False):
            outcome=run_milp(milp,c=c,integrality=integers,bounds=bounds,
                constraints=LinearConstraint(np.array(rows),np.array(lo),np.array(hi)),
                options=dict(mip_rel_gap=0.,time_limit=20.,presolve=presolve),serialize=True)
            if outcome.status==2:
                if presolve:continue
                return None
            if outcome.status!=0:raise ValueError('정책 조합 탐색의 최적 종료를 확인하지 못했습니다. 규모·조건을 줄여 다시 검토하세요.')
            try:quantities_of(outcome)
            except ValueError:
                if presolve:continue
                raise
            return outcome
    objective=vector();objective[:n]=cost if minimize_cost else [0]*n
    if not minimize_cost:objective[-1]=-1
    first=run(objective)
    if first is None:return dict(feasible=False,quantities=None,excluded=excluded)
    first_q=quantities_of(first);first_score=score(first_q)
    if minimize_cost:
        v=vector();v[:n]=cost;constraint(v,upper=money(first_q)//cost_unit)
        c=vector();c[-1]=-1
        second=run(c)
    else:
        anchor=first_score/scales[primary]
        v=vector();v[-1]=1;constraint(v,lower=anchor-roundoff(anchor))
        c=vector();c[:n]=cost
        second=run(c)
    if second is None:raise ValueError('정책 조합의 후속 비용 검증이 성립하지 않았습니다.')
    second_q=quantities_of(second);second_score=score(second_q)
    v=vector();v[:n]=cost;constraint(v,upper=money(second_q)//cost_unit)
    if minimize_cost:
        anchor=second_score/scales[primary]
        v=vector();v[-1]=1;constraint(v,lower=anchor-roundoff(anchor))
    c=vector();c[:n]=[1+(i+1)/(n+1) for i in range(n)]
    last=run(c)
    if last is None:raise ValueError('정책 조합의 정수 실행량을 확인하지 못했습니다.')
    quantities=quantities_of(last)
    protected_score=second_score if minimize_cost else first_score
    if score(quantities)<protected_score-roundoff(score(quantities),protected_score):
        raise ValueError('후속 정수 선택이 우선 감축 목표를 유지하지 못했습니다.')
    actual_cost=sum(q*a['public_cost_krw'] for q,a in zip(quantities,actions))
    if not minimum_spend_krw<=actual_cost<=budget_krw:raise ValueError('정수화 후 지출 범위를 벗어났습니다.')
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
            if value is None or value<target-roundoff(value,target):raise ValueError('정수화 후 물질별 목표를 만족하지 않습니다.')
    worst=min(effects[s][primary] for s in scenarios)
    return dict(feasible=True,quantities=quantities,public_cost_krw=actual_cost,
        effects_kg=effects,worst_primary_kg=worst,active_policies=sum(q>0 for q in quantities),
        excluded=excluded,solver='scipy.optimize.milp/HiGHS',optimal_within_declared_menu=True)
