"""Version 2: interval spending ceilings and duty-independent maintenance.

The physical response is the unchanged v1 cohort kernel. Fiscal constraints are
additional constraints on the same integer decisions, never extra cash grants.
"""
from copy import deepcopy
import math
import numpy as np
from scipy.optimize import Bounds,LinearConstraint,milp
from .native_milp import run_milp
from scipy.sparse import csr_matrix
from . import policy_pathways as v1
from .documents import fingerprint

VERSION='monthly_policy_pathways_v2'
LIMITS=[*v1.LIMITS,
    '정책별 지출 상한은 지정한 시작·종료 월의 설치비와 운영비 합계에 적용합니다. 전체 예산에 더하는 추가 교부금이 아니며 지정하지 않은 기간의 한도를 추정하지 않습니다.',
    '고정 관리비는 준공 후 수명 내에 가동률0이어도 발생합니다. 기존 월 운영 단가는 가동률에 비례하는 항목으로 유지하며 고정·변동 구분은 별도 입력 가정입니다.',
    '성과 분기는 전체 가용 예산을 변경합니다. 용도별 상한은 자동으로 증액하지 않으며 두 제약을 함께 적용합니다.']


def _legacy(request):
    r=deepcopy(request);r['schema']=1;r.pop('policy_spend_limits',None)
    for p in r['policies']:p.pop('fixed_opex_krw',None)
    return r


def promote(request):
    """Preserve legacy costs; do not infer a fixed share from an unsplit figure."""
    r=deepcopy(request)
    if r.get('schema')==2:return validate_request(r)
    v1.validate_request(r);r['schema']=2;r['policy_spend_limits']=[]
    for p in r['policies']:p['fixed_opex_krw']=[0]*r['months']
    r['provenance'].setdefault('conversation_assumptions',[]).append('비용 구분 전환: 기존 운영 단가는 가동률 비례 항목으로 유지. 별도 고정 관리비가 입력되지 않은 후보는0원 가정이며 현장 고정비가 없다는 뜻이 아님.')
    return r


def validate_request(request):
    r=deepcopy(request)
    if not isinstance(r,dict) or r.get('schema')!=2 or 'policy_spend_limits' not in r:raise ValueError('정책별 재정 입력 버전을 확인하세요.')
    v1.validate_request(_legacy(r));n=r['months'];ids={p['id'] for p in r['policies']}
    for p in r['policies']:
        if 'fixed_opex_krw' not in p:raise ValueError('정책별 고정 관리비를 별도로 명시하세요. 미입력 값을 현장0원으로 간주하지 않습니다.')
        v1._series(p['fixed_opex_krw'],n,'월별 고정 관리비',integer=True)
    if not isinstance(r['policy_spend_limits'],list) or len(r['policy_spend_limits'])>80:raise ValueError('용도별 지출 상한은 최대80개입니다.')
    seen=set()
    for limit in r['policy_spend_limits']:
        if not isinstance(limit,dict) or set(limit)!= {'policy','from_month','through_month','ceiling_krw','basis'}:raise ValueError('정책·시작월·종료월·지출 상한·근거를 명시하세요.')
        if limit['policy'] not in ids:raise ValueError('지출 상한에 해당하는 정책 후보가 없습니다.')
        a=v1._num(limit['from_month'],'용도별 상한 시작 월',0,n-1,True)
        b=v1._num(limit['through_month'],'용도별 상한 종료 월',a,n-1,True)
        v1._num(limit['ceiling_krw'],'용도별 지출 상한',integer=True)
        if not isinstance(limit['basis'],str) or not limit['basis'].strip():raise ValueError('용도별 예산의 출처·가정을 명시하세요.')
        key=(limit['policy'],a,b)
        if key in seen:raise ValueError('같은 정책·기간의 지출 상한이 중복됩니다.')
        seen.add(key)
    return r


def _matrices(r,*,cohort=v1._cohort):
    m=v1._matrices(_legacy(r),cohort=cohort);n=r['months'];m['policy_fixedcosts']={}
    for pi,p in enumerate(r['policies']):
        fixed_existing=np.zeros(n)
        def maintenance(commissioned):
            return np.array([p['fixed_opex_krw'][t] if 0<=t-commissioned<p['life_months'] else 0 for t in range(n)],dtype=float)
        for order in range(n):
            extra=maintenance(order+p['lead_months']);j=pi*n+order
            m['costs'][:,j]+=extra;m['op'][:,j]+=extra
        for old in p['existing']:
            extra=maintenance(-old['age_months'])*old['quantity']
            fixed_existing+=cohort(p,0,n,m['clock'],m['cases'],old)[0]*old['quantity']+extra
            m['fixedcost']+=extra;m['fixedop']+=extra
        m['policy_fixedcosts'][p['id']]=fixed_existing
    return m


def _constraints(r,m,budget):
    rows,low,high=v1._constraints(_legacy(r),m,budget);n=r['months'];ids=[p['id'] for p in r['policies']]
    for limit in r['policy_spend_limits']:
        a,b=limit['from_month'],limit['through_month']+1;pi=ids.index(limit['policy'])
        row=np.zeros(len(m['bounds']));row[pi*n:(pi+1)*n]=m['costs'][a:b,pi*n:(pi+1)*n].sum(axis=0)
        rows.append(row);low.append(-np.inf);high.append(limit['ceiling_krw']-m['policy_fixedcosts'][limit['policy']][a:b].sum())
    return rows,low,high


def _solve(r,m,budget):
    n=r['months'];nv=len(m['bounds']);si=v1.SPECIES.index(r['goal'])
    for p in r['policies']:
        if any(q is not None and q>math.floor(cap*uptake+1e-10) for q,cap,uptake in zip(p['orders'],p['capacity'],p['participation'])):
            return None,dict(status='infeasible',reason='fixed_orders_exceed_declared_delivery',solver_status=2)
    required=({r['goal']} if r['mode']=='max_reduction' else set())|{t['species'] for t in r['targets']}
    for pi,p in enumerate(r['policies']):
        if p['stock']==0 and not any(e['quantity'] for e in p['existing']):continue
        for s in required:
            if not all(m['known'][pi][:,v1.SPECIES.index(s)]):raise ValueError(p['name']+'의 '+s+' 효과 근거가 없어 이 목표의 최적화·충족 판정을 할 수 없습니다.')
    rows,lo,hi=_constraints(r,m,budget);discount=np.array([(1+r['discount_rate'])**(-t/12) for t in range(n)])
    c=discount@m['costs'];bounds=m['bounds'];robust=r['mode']=='max_reduction'
    if robust:
        rows=[np.r_[row,0.] for row in rows]
        for case in range(len(m['cases'])):
            rows.append(np.r_[-m['effects'][case,si].sum(axis=0),1.]);lo.append(-np.inf);hi.append(m['fixedeffect'][case,si].sum())
        objective=np.r_[np.zeros(nv),-1.];bounds=[*bounds,(-np.inf,np.inf)]
    else:objective=c
    def run(obj):
        return run_milp(milp,obj,integrality=np.r_[np.ones(nv),0] if robust else np.ones(nv),bounds=Bounds(*np.array(bounds).T),
            constraints=LinearConstraint(csr_matrix(np.array(rows)),np.array(lo),np.array(hi)),options={'time_limit':15.,'mip_rel_gap':0.})
    out=run(objective)
    if out.status!=0 or out.x is None:return None,dict(status='infeasible' if out.status==2 else 'not_proven',solver_status=int(out.status))
    if robust:
        optimum=float(out.x[-1]);rows.append(np.r_[np.zeros(nv),1.]);lo.append(optimum-max(1e-6,abs(optimum)*1e-8));hi.append(np.inf)
        secondary=run(np.r_[c,0.])
        if secondary.status==0 and secondary.x is not None:out=secondary
    return np.rint(out.x[:nv]).astype(int),dict(status='optimal_within_declared_model',method='robust_cohort_milp_fiscal_v2',mip_gap=float(out.mip_gap),objective='worst_case_cumulative_'+r['goal'] if robust else 'discounted_declared_cost')


def _adaptive_solve(r,m,budget,events):
    if not events:return _solve(r,m,budget)
    staged=deepcopy(r);current=np.array(r['budget_krw'],dtype=float);stages=[]
    q,solver=_solve(staged,m,current);stages.append(dict(known_through_month=r['frozen_months']-1,status=solver['status']))
    for event in events:
        cutoff=event['at_month']+1;previous=q
        if previous is None:previous=np.array([0 if v is None else v for p in staged['policies'] for v in p['orders']],dtype=int)
        for pi,p in enumerate(staged['policies']):p['orders'][:cutoff]=[int(v) for v in previous[pi*m['n']:pi*m['n']+cutoff]]
        staged['frozen_months']=max(staged['frozen_months'],cutoff)
        if event['triggered']:current[event['from_month']:]=np.floor(current[event['from_month']:]*event['budget_multiplier'])
        q,solver=_solve(staged,_matrices(staged,cohort=m.get('cohort',v1._cohort)),current)
        stages.append(dict(known_through_month=event['at_month'],status=solver['status'],observation_basis=event['basis'],fixed_prefix={p['id']:p['orders'][:cutoff] for p in staged['policies']}))
    if q is None:
        fixed=np.array([0 if v is None else v for p in staged['policies'] for v in p['orders']],dtype=int)
        return fixed,{**solver,'method':'rolling_horizon_cohort_milp_fiscal_v2','stages':stages,'remaining_plan_infeasible':True}
    return q,{**solver,'method':'rolling_horizon_cohort_milp_fiscal_v2','stages':stages}


def assess(request,*,cohort=v1._cohort):
    r=validate_request(request);m=_matrices(r,cohort=cohort);budget,events=v1._budget_rules(r);n=r['months']
    if r['mode']=='evaluate':q=np.array([v for p in r['policies'] for v in p['orders']],dtype=int);solver=dict(status='specified_schedule',method='cohort_simulation_fiscal_v2')
    else:q,solver=_adaptive_solve(r,m,budget,events)
    diagnostic=q is None or solver.get('remaining_plan_infeasible',False)
    if q is None:q=np.array([0 if v is None else v for p in r['policies'] for v in p['orders']],dtype=int)
    fixed=_legacy(r);fixed['mode']='evaluate'
    for pi,p in enumerate(fixed['policies']):p['orders']=[int(v) for v in q[pi*n:(pi+1)*n]]
    # Replay the unchanged physical kernel with fixed orders, then replace only
    # fiscal quantities. v1 records and hashes themselves are never rewritten.
    doc=v1.assess(fixed,cohort=cohort);doc.pop('seal');doc.update(schema=2,model=VERSION,request=r,solver=solver)
    costs=m['costs']@q+m['fixedcost'];operation=m['op']@q+m['fixedop'];cash=0.;expired=0.
    violations=[v for v in doc['violations'] if v['kind']!='budget']
    for t,row in enumerate(doc['monthly']):
        if t and not r['carryover'] and t%r['budget_period_months']==0:expired+=max(0,cash);cash=0.
        cash+=budget[t]-costs[t]
        variable=row['operation_krw']
        row.update(spend_krw=float(costs[t]),operation_krw=float(operation[t]),fixed_operation_krw=float(operation[t]-variable),variable_operation_krw=variable,installation_krw=float(costs[t]-operation[t]),cash_krw=float(cash),expired_krw=float(expired))
        if cash<-.01:violations.append(dict(month=t,kind='budget',gap_krw=-float(cash)))
    policy_costs={p['id']:m['costs'][:,pi*n:(pi+1)*n]@q[pi*n:(pi+1)*n]+m['policy_fixedcosts'][p['id']] for pi,p in enumerate(r['policies'])}
    limits=[]
    for limit in r['policy_spend_limits']:
        spent=float(policy_costs[limit['policy']][limit['from_month']:limit['through_month']+1].sum());gap=max(0,spent-limit['ceiling_krw'])
        limits.append(dict(**limit,spend_krw=spent,remaining_krw=float(limit['ceiling_krw']-spent),status='pass' if gap<=.01 else 'fail'))
        if gap>.01:violations.append(dict(kind='policy_spend_limit',policy=limit['policy'],from_month=limit['from_month'],through_month=limit['through_month'],gap_krw=gap))
    fixed_tail=0.
    for pi,p in enumerate(r['policies']):
        for order,quantity in enumerate(q[pi*n:(pi+1)*n]):
            commissioned=order+p['lead_months'];remaining=max(0,commissioned+p['life_months']-max(n,commissioned));fixed_tail+=int(quantity)*remaining*p['fixed_opex_krw'][-1]
        for old in p['existing']:fixed_tail+=old['quantity']*max(0,p['life_months']-old['age_months']-n)*p['fixed_opex_krw'][-1]
    doc['tail_operation_krw']+=float(fixed_tail)
    for p,row in zip(r['policies'],doc['tail_basis']):row.update(fixed_monthly_unit_cost_krw=p['fixed_opex_krw'][-1],basis='평가창 마지막 고정·변동 단가·가동률 연장 가정')
    doc.update(nominal_spend_krw=float(costs.sum()),discounted_spend_krw=float(sum(costs[t]/(1+r['discount_rate'])**(t/12) for t in range(n))),
        policy_spend_limits=limits,policy_monthly_spend_krw={pid:values.tolist() for pid,values in policy_costs.items()},violations=violations,conditions=LIMITS,
        status='diagnostic_no_feasible_plan' if diagnostic else 'specified_plan_violates_constraints' if violations else 'conditional_plan')
    doc['seal']=fingerprint(doc);return doc


def validate(doc):
    plain=deepcopy(doc);seal=plain.pop('seal',None)
    if doc.get('model')!=VERSION or fingerprint(plain)!=seal:raise ValueError('용도별 재정 계산 기록이 변경되었습니다.')
    if assess(doc['request'])!=doc:raise ValueError('용도별 재정 입력·월별 원장·재계산이 다릅니다.')
    return doc
