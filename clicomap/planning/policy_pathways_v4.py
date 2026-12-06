"""Cohort MILP with cost-specific matching and funded-payment obligations."""
from copy import deepcopy
import math

import numpy as np
from scipy.optimize import Bounds,LinearConstraint,milp
from .native_milp import run_milp

from . import policy_pathways as v1
from . import policy_pathways_v2 as v2
from . import policy_pathways_v3 as v3
from . import funding_accounts as accounts
from .documents import fingerprint
from .financing_contracts import promote,validate_request,legacy,cost_components
from .financing_constraints import system,allocation_objective,ledgers,allocation_violations

VERSION='monthly_policy_pathways_v4'
LIMITS=[*v3.LIMITS,
    '기존 비용 시계를 유지해 설치비는 발주 월, 운영·고정 관리비는 준공 후 가동·수명 조건의 월에 지급하는 시나리오입니다. 준공 후 보조금 정산 지연·선급금·차입은 별도 입력과 확장이 필요합니다.',
    '매칭은 명시한 정책·비용·기간에만 적용합니다. 월별 분담과 기간 합계 분담을 구분하며 재원 대여·선지급 후 재원 간 보전·반환 정산은 모형에 포함하지 않습니다.',
    '최소 집행은 모형상 실제 재원 지급액의 명목 합계입니다. 계약·발주 총액이나 미지급 필요비용으로 집행 의무를 충족한 것으로 보지 않습니다.',
    '금액은 연속적인 원 단위 계산입니다. 현장 정산의 원 단위 반올림·부가세·보조금 법령 적용은 별도 확인이 필요합니다.',
    '필수 최소 집행을 충족할 수 없으면 다른 제약을 유지한 채 집행 부족액 합계를 줄인 진단안을 제시할 수 있습니다. 원래 제약을 충족한 추천안이 아닙니다.']


def _run(rows,obj,bounds,integer):
    return run_milp(milp,np.asarray(obj),integrality=np.asarray(integer),bounds=Bounds(*np.asarray(bounds).T),
                constraints=LinearConstraint(rows.matrix(),np.asarray(rows.low),np.asarray(rows.high)),
                options={'time_limit':15.,'mip_rel_gap':0.})


def _lock(rows,objective,value,*,minimum=True):
    eps=0. if minimum and abs(value)<=1e-8 else max(1e-6,abs(float(value))*1e-10)
    rows.add(objective,high=float(value)+eps) if minimum else rows.add(objective,low=float(value)-eps)


def _optimize(r,m,grants,components,*,soft=False,frozen_payments=None,frozen_allocations=None):
    rows,l=system(r,m,grants,components,soft_minimum=soft,frozen_payments=frozen_payments,frozen_allocations=frozen_allocations)
    n=r['months'];nq=l['nq'];robust=r['mode']=='max_reduction'
    bounds=[m['bounds'][pi*n+t] if order is None else (order,order)
            for pi,p in enumerate(r['policies']) for t,order in enumerate(p['orders'])]+[(0,np.inf)]*(l['size']-nq)
    if robust:
        z=rows.size;rows.size+=1;bounds.append((-np.inf,np.inf));si=v1.SPECIES.index(r['goal'])
        for case in range(len(m['cases'])):
            values={int(j):-float(v) for j,v in enumerate(m['effects'][case,si].sum(axis=0)) if v};values[z]=1.
            rows.add(values,high=float(m['fixedeffect'][case,si].sum()))
    integer=np.r_[np.ones(nq),np.zeros(rows.size-nq)];slack_optimum=None
    if soft:
        objective=np.zeros(rows.size)
        for j in l['slack'].values():objective[j]=1.
        out=_run(rows,objective,bounds,integer)
        if out.status!=0 or out.x is None:return None,None,dict(status='infeasible' if out.status==2 else 'not_proven',solver_status=int(out.status)),l
        slack_optimum=float(objective@out.x);_lock(rows,objective,slack_optimum)
    discount=np.array([(1+r['discount_rate'])**(-t/12) for t in range(n)]);cost=np.zeros(rows.size);cost[:nq]=discount@m['costs']
    objective=np.zeros(rows.size) if robust else cost.copy()
    if robust:objective[z]=-1.
    out=_run(rows,objective,bounds,integer)
    if out.status!=0 or out.x is None:return None,None,dict(status='infeasible' if out.status==2 else 'not_proven',solver_status=int(out.status)),l
    tie='not_requested'
    if robust:
        effect=-float(out.fun);_lock(rows,{z:1.},effect,minimum=False)
        secondary=_run(rows,cost,bounds,integer)
        tie='optimal' if secondary.status==0 and secondary.x is not None else 'not_proven'
        if tie=='optimal':out=secondary
    q=np.rint(out.x[:nq]).astype(int)
    canonical_objective=np.r_[allocation_objective(r,l),0.] if robust else allocation_objective(r,l)
    canonical=_run(rows,canonical_objective,[(int(v),int(v)) for v in q]+bounds[nq:],np.zeros(rows.size))
    if canonical.status==0 and canonical.x is not None:out=canonical
    return q,out.x,dict(status='optimal_within_declared_model',method='cohort_milp_matching_v4',
        objective='worst_case_cumulative_'+r['goal'] if robust else 'discounted_declared_cost',
        cost_tie_break=tie,account_allocation='canonical' if canonical.status==0 else 'feasible',
        minimum_relaxed=soft,minimum_shortfall_objective_krw=slack_optimum),l


def _solve(r,m,grants,components,*,frozen_payments=None,frozen_allocations=None):
    for p in r['policies']:
        if any(q is not None and q>math.floor(cap*uptake+1e-10) for q,cap,uptake in zip(p['orders'],p['capacity'],p['participation'])):
            return None,None,dict(status='infeasible',reason='fixed_orders_exceed_declared_delivery',proven_infeasible=True),None
    required=({r['goal']} if r['mode']=='max_reduction' else set())|{t['species'] for t in r['targets']}
    for pi,p in enumerate(r['policies']):
        if p['stock']==0 and not any(e['quantity'] for e in p['existing']):continue
        for species in required:
            if not all(m['known'][pi][:,v1.SPECIES.index(species)]):raise ValueError(p['name']+'의 '+species+' 효과 근거가 없어 이 목표를 최적화하지 않습니다.')
    q,x,solver,l=_optimize(r,m,grants,components,frozen_payments=frozen_payments,frozen_allocations=frozen_allocations)
    if q is None and solver['status']=='infeasible' and r['financing']['minimum_spend']:
        q,x,relaxed,l=_optimize(r,m,grants,components,soft=True,frozen_payments=frozen_payments,frozen_allocations=frozen_allocations)
        solver={**relaxed,'hard_solver_status':solver.get('solver_status'),'proven_infeasible':True}
    elif q is None:solver['proven_infeasible']=solver['status']=='infeasible'
    return q,x,solver,l


def _allocate(r,m,grants,components,q,*,frozen_payments=None,frozen_allocations=None):
    rows,l=system(r,m,grants,components,diagnostic=True,soft_minimum=True,physical=False,
                  frozen_payments=frozen_payments,frozen_allocations=frozen_allocations)
    n=r['months'];nq=l['nq'];bounds=[(int(v),int(v)) for v in q]+[(0,np.inf)]*(rows.size-nq)
    objective=np.zeros(rows.size);objective[nq+l['nf']*n:nq+l['nf']*n+n]=1.
    out=_run(rows,objective,bounds,np.zeros(rows.size))
    if out.status!=0 or out.x is None:raise ValueError('확정 지급·비용별 지급·교부·매칭 조건이 서로 맞지 않아 원장을 구성하지 못했습니다.')
    _lock(rows,objective,float(out.fun))
    if l['slack']:
        shortfall=np.zeros(rows.size)
        for j in l['slack'].values():shortfall[j]=1.
        candidate=_run(rows,shortfall,bounds,np.zeros(rows.size))
        if candidate.status==0 and candidate.x is not None:
            out=candidate;_lock(rows,shortfall,float(out.fun))
    canonical=_run(rows,allocation_objective(r,l),bounds,np.zeros(rows.size))
    if canonical.status==0 and canonical.x is not None:out=canonical
    return out.x,l


def _adaptive(r,m,grants,events,components):
    staged=deepcopy(r);current={f['id']:np.asarray(f['grants_krw'],dtype=float) for f in r['funds']};stages=[];prefix_d=None;prefix_y=None
    q,x,solver,l=_solve(staged,m,current,components)
    if not events:return q,x,solver,l
    stages.append(dict(known_through_month=r['frozen_months']-1,status=solver['status'],minimum_relaxed=solver.get('minimum_relaxed',False)))
    for event in events:
        cutoff=event['at_month']+1
        if q is None:
            q=np.array([0 if v is None else v for p in staged['policies'] for v in p['orders']],dtype=int)
            x,l=_allocate(staged,m,current,components,q,frozen_payments=prefix_d,frozen_allocations=prefix_y)
        for pi,p in enumerate(staged['policies']):p['orders'][:cutoff]=[int(v) for v in q[pi*m['n']:pi*m['n']+cutoff]]
        prefix_d=x[l['nq']:l['nq']+l['nf']*r['months']].reshape(l['nf'],r['months'])[:,:cutoff].tolist()
        # Freeze semantic allocation keys; diagnostic gap variables may change
        # column offsets but must never change historical payment ownership.
        prefix_y={key:float(x[j]) for key,j in l['y'].items() if key[-1]<cutoff}
        staged['frozen_months']=max(staged['frozen_months'],cutoff)
        if event['triggered']:current[event['fund']][event['from_month']:]=np.floor(current[event['fund']][event['from_month']:]*event['budget_multiplier'])
        q,x,solver,l=_solve(staged,m,current,components,frozen_payments=prefix_d,frozen_allocations=prefix_y)
        stages.append(dict(known_through_month=event['at_month'],status=solver['status'],minimum_relaxed=solver.get('minimum_relaxed',False),
            fixed_prefix={p['id']:p['orders'][:cutoff] for p in staged['policies']},fixed_account_payments=deepcopy(prefix_d),
            fixed_allocations=[dict(fund=r['funds'][fi]['id'],policy=r['policies'][pi]['id'],component=('capex','variable_opex','fixed_opex')[ci],month=t,payment_krw=value)
                for (fi,pi,ci,t),value in prefix_y.items()]))
    if q is None:
        q=np.array([0 if v is None else v for p in staged['policies'] for v in p['orders']],dtype=int)
        x,l=_allocate(staged,m,current,components,q,frozen_payments=prefix_d,frozen_allocations=prefix_y)
        solver={**solver,'remaining_plan_infeasible':True}
    return q,x,{**solver,'method':'rolling_horizon_matching_v4','stages':stages},l


def assess(request,*,cohort=v1._cohort):
    r=validate_request(request);r3=legacy(r);plain=v3._legacy(r3);m=v2._matrices(plain,cohort=cohort);components=cost_components(r,m)
    grants,events=accounts.events(r3)
    if r['mode']=='evaluate':
        q=np.array([v for p in r['policies'] for v in p['orders']],dtype=int);x,l=_allocate(r,m,grants,components,q)
        solver=dict(status='specified_schedule',method='cohort_matching_simulation_v4')
    else:q,x,solver,l=_adaptive(r,m,grants,events,components)
    diagnostic=q is None or solver.get('remaining_plan_infeasible',False) or solver.get('minimum_relaxed',False)
    if q is None:
        q=np.array([0 if v is None else v for p in r['policies'] for v in p['orders']],dtype=int);x,l=_allocate(r,m,grants,components,q)
    draws,allocations,matching,minimum=ledgers(r,q,x,l,components)
    plain['mode']='evaluate';plain['observations']=[]
    for pi,p in enumerate(plain['policies']):p['orders']=[int(v) for v in q[pi*r['months']:(pi+1)*r['months']]]
    doc=v2.assess(plain,cohort=cohort);doc.pop('seal');costs=[row['spend_krw'] for row in doc['monthly']]
    fund_rows,gaps,issues=accounts.ledger(r3,grants,draws,costs)
    violations=[v for v in doc['violations'] if v['kind']!='budget']+issues+allocation_violations(r,q,x,l,components)
    violations.extend(dict(kind='minimum_spend',target=x['target'],gap_krw=x['shortfall_krw']) for x in minimum if x['status']=='shortfall')
    violations.extend(dict(kind='matching',rule=x['rule'],gap_krw=max(x['unpaid_krw'],x['maximum_deviation_krw'])) for x in matching if x['status'] not in ('pass','not_applicable_zero_cost'))
    for t,row in enumerate(doc['monthly']):
        selected=[x for x in fund_rows if x['month_index']==t]
        row.update(budget_krw=sum(x['grant_krw'] for x in selected),cash_krw=sum(x['cash_krw'] for x in selected),
                   expired_krw=sum(x['cumulative_expired_krw'] for x in selected),unfunded_spend_krw=gaps[t])
    doc.update(schema=4,model=VERSION,request=r,solver=solver,fund_ledger=fund_rows,allocation_ledger=allocations,
        matching_ledger=matching,minimum_spend_ledger=minimum,branch_events=events,violations=violations,conditions=LIMITS,
        unpaid_expense_krw=float(sum(gaps)),status='diagnostic_no_feasible_plan' if diagnostic else 'specified_plan_violates_constraints' if violations else 'conditional_plan')
    doc['seal']=fingerprint(doc);return doc


def validate(doc):
    plain=deepcopy(doc);seal=plain.pop('seal',None)
    if doc.get('model')!=VERSION or fingerprint(plain)!=seal:raise ValueError('매칭·집행 계산 기록이 변경되었습니다.')
    if assess(doc['request'])!=doc:raise ValueError('매칭·최소 집행의 입력·분담·지급·재계산이 다릅니다.')
    return doc
