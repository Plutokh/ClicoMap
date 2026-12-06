"""Versioned cohort decisions with ring-fenced cash, expiry and scoped rules."""
from copy import deepcopy
import math
import numpy as np
from scipy.optimize import Bounds,LinearConstraint,milp
from .native_milp import run_milp
from scipy.sparse import csr_matrix
from . import policy_pathways as v1
from . import policy_pathways_v2 as v2
from . import funding_accounts as accounts
from .documents import fingerprint

VERSION='monthly_policy_pathways_v3'
LIMITS=[*v2.LIMITS[:-1],
    '계정별 교부금·지급 가능 정책·소멸 월에 따라 재원을 추적합니다. 지정 정책의 재원을 다른 정책에 전용하거나 전체 예산에 추가 수입으로 합산하지 않습니다.',
    '계정 잔액과 불용은 입력 재정 시나리오의 계산값이며 실제 은행·회계 관측이 아닙니다. 계정의 이월·소멸 조건을 확인해야 합니다.',
    '성과 분기는 명시한 계정의 미래 교부금만 변경합니다. 판단 전 발주와 계정 지급 내역을 고정하며 미래 가정으로 과거 재원을 재배분하지 않습니다.',
    '지정 계획에 재원 부족이 있으면 필요한 비용과 지급하지 못한 비용을 별도로 표시합니다. 보유 잔액이 다른 정책에 묶여 있으면 지출 가능 재원으로 간주하지 않습니다.']


def _legacy(r):
    plain=deepcopy(r);plain['schema']=2;plain.pop('funds',None);plain['rules']=[]
    return plain


def promote(request):
    if request.get('schema')==3:return validate_request(request)
    r=v2.promote(request);r['schema']=3;n=r['months']
    if r['frozen_months']:raise ValueError('과거 실적이 확정된 계획을 계정 모델로 전환하려면 계정별 실제 지급 내역을 사업 입력 파일에 명시해 주세요.')
    expiry=[] if r['carryover'] else list(range(r['budget_period_months']-1,n,r['budget_period_months']))
    r['funds']=[dict(id='shared',name='공통 재원',policy=None,grants_krw=deepcopy(r['budget_krw']),fixed_payments_krw=[None]*n,expiry_months=expiry,basis='기존 월별 전체 예산과 이월 조건을 공통 계정으로 유지한 계획')]
    for rule in r['rules']:rule['fund']='shared'
    return validate_request(r)


def validate_request(request):
    if not isinstance(request,dict) or request.get('schema')!=3 or 'funds' not in request:raise ValueError('재원 계정 입력 버전을 확인하세요.')
    r=deepcopy(request);v2.validate_request(_legacy(r));accounts.validate(r)
    return r


def _run(obj,rows,lo,hi,bounds,integer):
    return run_milp(milp,obj,integrality=integer,bounds=Bounds(*np.array(bounds).T),
        constraints=LinearConstraint(csr_matrix(np.array(rows)),np.array(lo),np.array(hi)),options={'time_limit':15.,'mip_rel_gap':0.})


def _solve(r,m,grants,frozen_draws=None):
    n=r['months'];nq=len(m['bounds']);nd=len(r['funds'])*n;size=nq+nd;si=v1.SPECIES.index(r['goal'])
    for p in r['policies']:
        if any(q is not None and q>math.floor(cap*uptake+1e-10) for q,cap,uptake in zip(p['orders'],p['capacity'],p['participation'])):
            return None,None,dict(status='infeasible',reason='fixed_orders_exceed_declared_delivery',solver_status=2)
    required=({r['goal']} if r['mode']=='max_reduction' else set())|{t['species'] for t in r['targets']}
    for pi,p in enumerate(r['policies']):
        if p['stock']==0 and not any(e['quantity'] for e in p['existing']):continue
        for species in required:
            if not all(m['known'][pi][:,v1.SPECIES.index(species)]):raise ValueError(p['name']+'의 '+species+' 효과 근거가 없어 이 목표의 최적화·충족 판정을 할 수 없습니다.')
    # Replace the pooled-cash rows; physical, target and spending-cap rows stay.
    base,lo,hi=v2._constraints(_legacy(r),m,np.array(r['budget_krw'],dtype=float))
    rows=[np.r_[row,np.zeros(nd)] for row in base[n:]];lo=lo[n:];hi=hi[n:]
    finance,a,b=accounts.constraints(r,m,grants,frozen_draws=frozen_draws)
    rows.extend(finance);lo.extend(a);hi.extend(b)
    discount=np.array([(1+r['discount_rate'])**(-t/12) for t in range(n)]);cost=np.r_[discount@m['costs'],np.zeros(nd)]
    # Kernels are unchanged between funding stages, but committed quantities
    # are new hard bounds. Reusing initial bounds would permit hindsight swaps
    # between equally priced policies even with past account payments fixed.
    quantity_bounds=[m['bounds'][pi*n+t] if value is None else (value,value) for pi,p in enumerate(r['policies']) for t,value in enumerate(p['orders'])]
    bounds=[*quantity_bounds,*[(0,np.inf)]*nd];integer=np.r_[np.ones(nq),np.zeros(nd)];robust=r['mode']=='max_reduction'
    if robust:
        rows=[np.r_[row,0.] for row in rows]
        for case in range(len(m['cases'])):
            rows.append(np.r_[-m['effects'][case,si].sum(axis=0),np.zeros(nd),1.]);lo.append(-np.inf);hi.append(m['fixedeffect'][case,si].sum())
        obj=np.r_[np.zeros(size),-1.];bounds.append((-np.inf,np.inf));integer=np.r_[integer,0]
    else:obj=cost
    out=_run(obj,rows,lo,hi,bounds,integer)
    if out.status!=0 or out.x is None:return None,None,dict(status='infeasible' if out.status==2 else 'not_proven',solver_status=int(out.status))
    if robust:
        optimum=float(out.x[-1]);rows.append(np.r_[np.zeros(size),1.]);lo.append(optimum-max(1e-6,abs(optimum)*1e-8));hi.append(np.inf)
        secondary=_run(np.r_[cost,0.],rows,lo,hi,bounds,integer)
        if secondary.status==0 and secondary.x is not None:out=secondary
    q=np.rint(out.x[:nq]).astype(int)
    # A separate fixed-quantity tie-break selects a reproducible account ledger.
    fixed_bounds=[(int(v),int(v)) for v in q]+bounds[nq:]
    objective=accounts.allocation_objective(r,nq)
    canonical=_run(np.r_[objective,0.] if robust else objective,rows,lo,hi,fixed_bounds,np.zeros(len(integer)))
    if canonical.status==0 and canonical.x is not None:out=canonical
    draws=np.maximum(0,out.x[nq:nq+nd]).reshape(len(r['funds']),n)
    return q,draws,dict(status='optimal_within_declared_model',method='cohort_milp_accounts_v3',objective='worst_case_cumulative_'+r['goal'] if robust else 'discounted_declared_cost',cost_tie_break='optimal' if robust and secondary.status==0 else 'not_proven' if robust else 'not_requested',account_allocation='expiry_priority_fixed_quantities' if canonical.status==0 else 'feasible_joint_allocation')


def _allocate(r,m,grants,q,frozen_draws=None):
    """Diagnose a fixed schedule without pretending unavailable money was paid."""
    n=r['months'];nq=len(q);nd=len(r['funds'])*n
    rows,lo,hi=accounts.constraints(r,m,grants,frozen_draws=frozen_draws,gaps=True)
    bounds=[(int(v),int(v)) for v in q]+[(0,np.inf)]*(nd+n)
    obj=np.r_[np.zeros(nq+nd),np.ones(n)];out=_run(obj,rows,lo,hi,bounds,np.zeros(len(bounds)))
    if out.status!=0 or out.x is None:raise ValueError('확정 지급 내역과 계정 교부·소멸 조건이 일치하지 않아 재원 원장을 구성하지 못했습니다.')
    gap=float(sum(out.x[nq+nd:]));row=np.r_[np.zeros(nq+nd),np.ones(n)];rows.append(row);lo.append(gap);hi.append(gap)
    second=_run(accounts.allocation_objective(r,nq,gaps=True),rows,lo,hi,bounds,np.zeros(len(bounds)))
    if second.status==0 and second.x is not None:out=second
    return np.maximum(0,out.x[nq:nq+nd]).reshape(len(r['funds']),n)


def _adaptive(r,m,events):
    staged=deepcopy(r);grants={f['id']:np.array(f['grants_krw'],dtype=float) for f in r['funds']};stages=[];prefix=None
    q,draws,solver=_solve(staged,m,grants)
    if not events:return q,draws,solver,prefix
    stages.append(dict(known_through_month=r['frozen_months']-1,status=solver['status']))
    for event in events:
        cutoff=event['at_month']+1
        if q is None:q=np.array([0 if v is None else v for p in staged['policies'] for v in p['orders']],dtype=int);draws=_allocate(staged,m,grants,q,prefix)
        for pi,p in enumerate(staged['policies']):p['orders'][:cutoff]=[int(v) for v in q[pi*m['n']:pi*m['n']+cutoff]]
        prefix=draws[:,:cutoff].tolist();staged['frozen_months']=max(staged['frozen_months'],cutoff)
        if event['triggered']:grants[event['fund']][event['from_month']:]=np.floor(grants[event['fund']][event['from_month']:]*event['budget_multiplier'])
        q,draws,solver=_solve(staged,m,grants,prefix)
        stages.append(dict(known_through_month=event['at_month'],status=solver['status'],fixed_prefix={p['id']:p['orders'][:cutoff] for p in staged['policies']},fixed_account_payments=deepcopy(prefix)))
    if q is None:
        q=np.array([0 if v is None else v for p in staged['policies'] for v in p['orders']],dtype=int);draws=_allocate(staged,m,grants,q,prefix)
        solver={**solver,'remaining_plan_infeasible':True}
    return q,draws,{**solver,'method':'rolling_horizon_accounts_v3','stages':stages},prefix


def assess(request,*,cohort=v1._cohort):
    r=validate_request(request);plain=_legacy(r);m=v2._matrices(plain,cohort=cohort);n=r['months'];grants,events=accounts.events(r)
    if r['mode']=='evaluate':
        q=np.array([v for p in r['policies'] for v in p['orders']],dtype=int);draws=_allocate(r,m,grants,q);solver=dict(status='specified_schedule',method='cohort_accounts_simulation_v3')
    else:q,draws,solver,_=_adaptive(r,m,events)
    diagnostic=q is None or solver.get('remaining_plan_infeasible',False)
    if q is None:
        q=np.array([0 if v is None else v for p in r['policies'] for v in p['orders']],dtype=int);draws=_allocate(r,m,grants,q)
    plain['mode']='evaluate';plain['observations']=[]
    for pi,p in enumerate(plain['policies']):p['orders']=[int(v) for v in q[pi*n:(pi+1)*n]]
    doc=v2.assess(plain,cohort=cohort);doc.pop('seal');costs=[m['spend_krw'] for m in doc['monthly']]
    rows,gaps,issues=accounts.ledger(r,grants,draws,costs)
    violations=[v for v in doc['violations'] if v['kind']!='budget']+issues
    for t,row in enumerate(doc['monthly']):
        funds=[x for x in rows if x['month_index']==t]
        row.update(budget_krw=sum(x['grant_krw'] for x in funds),cash_krw=sum(x['cash_krw'] for x in funds),expired_krw=sum(x['cumulative_expired_krw'] for x in funds),unfunded_spend_krw=gaps[t])
    doc.update(schema=3,model=VERSION,request=r,solver=solver,fund_ledger=rows,branch_events=events,violations=violations,conditions=LIMITS,
        unpaid_expense_krw=float(sum(gaps)),status='diagnostic_no_feasible_plan' if diagnostic else 'specified_plan_violates_constraints' if violations else 'conditional_plan')
    doc['seal']=fingerprint(doc);return doc


def validate(doc):
    plain=deepcopy(doc);seal=plain.pop('seal',None)
    if doc.get('model')!=VERSION or fingerprint(plain)!=seal:raise ValueError('재원 계정 계산 기록이 변경되었습니다.')
    if assess(doc['request'])!=doc:raise ValueError('재원 계정의 입력·지급·잔액·재계산이 다릅니다.')
    return doc
