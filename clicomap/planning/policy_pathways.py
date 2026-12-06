"""Monthly cohort planning with cash constraints and explicit response scenarios.

The response kernel is nonlinear in age (lag, exponential ramp and decay).
Conditional on those declared kernels, cohort quantities form a mixed integer
linear program. Cases have no invented probabilities. No ambient/health model.
"""
from copy import deepcopy
from datetime import date
import math
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from .native_milp import run_milp
from scipy.sparse import csr_matrix
from .documents import fingerprint
from clicomap.scenarios.emission_inventory import SPECIES as SPECIES_METADATA

SPECIES=tuple(SPECIES_METADATA)

VERSION='monthly_policy_pathways_v1'
LIMITS=[
 '월별 발주·준공 코호트의 직접 배출 변화입니다. 대기농도·건강·인과효과·사회적 B/C로 자동 환산하지 않습니다.',
 '참여율·가동률·효과 지연·성능 저하·수명과 미래 단가는 입력 시나리오입니다. 추정 확률이나 보장된 성과가 아닙니다.',
 '설치비는 발주월에 전액 지출하는 조건입니다. 반복 운영비는 준공 후 수명 동안 계산하며 효과 지연 중에도 발생합니다.',
 '최적화는 입력한 후보·재고·설치 상한·경우 안에서만 수행합니다. 조사한 모든 정책의 최적안이라는 뜻이 아닙니다.',
 '공통 배출원은 물질별 월 상한을 입력해야 함께 최적화할 수 있습니다. 상한만으로 정책 간 화학반응·상호작용을 추정하지 않습니다.',
 '평가창 밖 관리비는 마지막 입력 단가·가동률을 연장한 별도 명목 부담입니다. 잔존가치나 총 생애주기 비용이 아닙니다.'
]

def months(start,count):
    first=date.fromisoformat(start+'-01')
    return [f'{(first.year*12+first.month-1+i)//12:04}-{(first.month-1+i)%12+1:02}' for i in range(count)]

def _num(x,label,lo=0,hi=1e15,integer=False):
    if type(x) not in (int,float) or not math.isfinite(x) or not lo<=x<=hi or integer and type(x) is not int:
        raise ValueError(label+'의 유한한 값·범위·단위를 확인하세요.')
    return x

def _series(x,n,label,lo=0,hi=1e15,integer=False):
    if not isinstance(x,list) or len(x)!=n:raise ValueError(label+'은 평가 월수와 같은 길이의 월별 표가 필요합니다.')
    return [_num(v,label,lo,hi,integer) for v in x]

def validate_request(request):
    r=deepcopy(request)
    required={'schema','region','region_name','start','months','mode','goal','budget_krw','carryover','budget_period_months','discount_rate','policies','targets','rules','observations','frozen_months','cost_scope','source_limits','provenance'}
    if not isinstance(r,dict) or set(r)!=required or r['schema']!=1:raise ValueError('기간별 실행계획 입력 버전·항목을 확인하세요.')
    if not isinstance(r['region'],str) or len(r['region'])!=5 or not r['region'].isdigit() or not isinstance(r['region_name'],str) or not r['region_name'].strip():raise ValueError('대상 지역 코드와 이름을 명시하세요. 지역 입력만으로 현장 근거를 확보한 것은 아닙니다.')
    if not isinstance(r['provenance'],dict) or r['provenance'].get('kind') not in ('synthetic','public_proxy','user_declared','mixed_public_and_declared'):raise ValueError('공개자료 대용·사용자 입력·합성 시험의 근거 구분이 필요합니다.')
    n=int(_num(r['months'],'기간',1,120,True));months(r['start'],n)
    if r['mode'] not in ('evaluate','max_reduction','min_cost') or r['goal'] not in SPECIES:raise ValueError('평가 방식과 우선 물질을 확인하세요.')
    _series(r['budget_krw'],n,'월별 가용 예산',integer=True)
    if type(r['carryover']) is not bool:raise ValueError('예산 이월 허용 여부를 명시하세요.')
    _num(r['budget_period_months'],'예산 소멸 주기',1,120,True);_num(r['discount_rate'],'연 할인율',0,1)
    _num(r['frozen_months'],'확정된 과거 월수',0,n,True)
    if r['cost_scope'] not in ('public_support','project_cost'):raise ValueError('공공지원금과 사업 비용의 범위를 명시하세요.')
    if not isinstance(r['policies'],list) or not 1<=len(r['policies'])<=8:raise ValueError('정책 후보는1~8개입니다.')
    ids=[];cases=None
    allowed={'id','name','domain','pool','stock','capacity','participation','capex_krw','opex_krw','duty','orders','existing','lead_months','lag_months','ramp_months','life_months','decay_annual','seasonal_weights','effects_annual_kg','effect_basis','cost_basis','monthly_effects_kg','monthly_activity','activity_limit'}
    needed=allowed-{'monthly_effects_kg','monthly_activity','activity_limit'}
    for p in r['policies']:
        if not isinstance(p,dict) or set(p)-allowed or needed-set(p):raise ValueError('정책별 효과·비용·실행 입력을 확인하세요.')
        if any(not isinstance(p[k],str) or not p[k].strip() for k in ('id','name','domain','pool','effect_basis','cost_basis')):raise ValueError('정책 이름·배출원·근거 구분이 필요합니다.')
        ids.append(p['id']);_num(p['stock'],'신규 설치 적격 재고 상한',0,100000,True)
        _series(p['capacity'],n,'월별 신규 시공 상한',0,100000,True)
        for key in ('participation','duty'):_series(p[key],n,key,0,1)
        for key in ('capex_krw','opex_krw'):_series(p[key],n,key,integer=True)
        if not isinstance(p['orders'],list) or len(p['orders'])!=n:raise ValueError('월별 고정 발주량 또는 미정(null) 표가 필요합니다.')
        for t,v in enumerate(p['orders']):
            if v is None:
                if r['mode']=='evaluate' or t<r['frozen_months']:raise ValueError('평가 모드와 확정 과거에는 발주 실적을 명시해야 합니다.')
            else:_num(v,'고정 발주량',0,100000,True)
        for k,lo,hi in [('lead_months',0,120),('lag_months',0,120),('life_months',1,240)]:_num(p[k],k,lo,hi,True)
        _num(p['ramp_months'],'효과 상승 시간상수',0,120);_num(p['decay_annual'],'연 성능 저하율',0,.99)
        weights=_series(p['seasonal_weights'],12,'달력 월별 효과 비중',0,1)
        if not math.isclose(sum(weights),1,abs_tol=1e-9):raise ValueError('달력 월별 효과 비중 합은1이어야 합니다.')
        effects=p['effects_annual_kg']
        if not isinstance(effects,dict) or not 1<=len(effects)<=12 or any(not isinstance(c,str) or not c for c in effects):raise ValueError('효과 경우를1~12개 명시하세요.')
        if cases is not None and set(cases)!=set(effects):raise ValueError('후보별 효과 경우의 이름이 같아야 합니다.')
        cases=sorted(effects)
        for e in effects.values():
            if not isinstance(e,dict) or not e or set(e)-set(SPECIES):raise ValueError('효과 물질은9종의 kg/대/년입니다.')
            for val in e.values():
                if val is not None:_num(val,'물질별 연간 순감축량',-1e12,1e12)
        if not isinstance(p['existing'],list):raise ValueError('기존 설치분은 대수·준공 후 경과 월수 표입니다.')
        for e in p['existing']:
            if not isinstance(e,dict) or set(e)!= {'quantity','age_months','activity_used'}:raise ValueError('기존 설치분의 수량·경과 월수·기사용량을 명시하세요.')
            _num(e['quantity'],'기존 대수',0,100000,True);_num(e['age_months'],'준공 후 경과 월수',0,240,True);_num(e['activity_used'],'기존 사용량',0,1e15)
        if 'monthly_effects_kg' in p:
            if set(p['monthly_effects_kg'])!=set(cases):raise ValueError('월별 물리효과 경우가 다릅니다.')
            for c,es in p['monthly_effects_kg'].items():
                if set(es)!=set(effects[c]):raise ValueError('월별 물리효과 물질이 다릅니다.')
                for s,values in es.items():
                    if (values is None)!=(effects[c][s] is None):raise ValueError('미확보 물질과 월별 물리효과의 근거 상태가 다릅니다.')
                    if values is not None:_series(values,n,'월별 대당 물리효과',-1e12,1e12)
            _series(p.get('monthly_activity'),n,'보장 범위 활동량');_num(p.get('activity_limit'),'보장 활동량',0,1e15)
    if len(ids)!=len(set(ids)):raise ValueError('정책 ID가 중복됩니다.')
    if not isinstance(r['targets'],list) or not isinstance(r['source_limits'],list):raise ValueError('목표와 공통 배출원 상한은 표입니다.')
    for target in r['targets']:
        if set(target)!= {'month','species','minimum_kg','kind'} or target['species'] not in SPECIES or target['kind'] not in ('cumulative','monthly','yearly'):raise ValueError('물질별 목표의 마감 월과 누적·당월·사업연차 구분을 확인하세요.')
        _num(target['month'],'목표 마감 월',0,n-1,True);_num(target['minimum_kg'],'최소 감축 목표',0,1e12)
        if target['kind']=='yearly' and (target['month']+1)%12:
            raise ValueError('사업연차 목표의 마감은 사업 시작 월부터 12개월 단위여야 합니다.')
    seen_bounds=set()
    for bound in r['source_limits']:
        if set(bound)!= {'pool','species','monthly_kg'} or bound['species'] not in SPECIES:raise ValueError('공통 배출원 상한을 확인하세요.')
        key=(bound['pool'],bound['species'])
        if bound['pool'] not in {p['pool'] for p in r['policies']} or key in seen_bounds:raise ValueError('공통 배출원의 이름·물질 상한이 없거나 중복됩니다.')
        seen_bounds.add(key)
        _series(bound['monthly_kg'],n,'공통 배출원 월별 상한')
    for pool in {p['pool'] for p in r['policies']}:
        overlapping=[p for p in r['policies'] if p['pool']==pool]
        if len(overlapping)>1:
            known={s for p in overlapping for c in cases for s,v in p['effects_annual_kg'][c].items() if v is not None}
            if any(not any(b['pool']==pool and b['species']==s for b in r['source_limits']) for s in known):raise ValueError('같은 배출원에 여러 정책을 적용합니다. 공동 물질별 월 상한 또는 독립 배출원 구분이 필요합니다.')
    if r['mode']=='min_cost' and not r['targets']:raise ValueError('최소 지출 계획에는 물질·감축량·마감시점 목표가 필요합니다.')
    return r

def _budget_rules(r):
    n=r['months'];budget=np.array(r['budget_krw'],dtype=float);events=[]
    if not isinstance(r['rules'],list) or not isinstance(r['observations'],list):raise ValueError('분기 규칙과 관측 표를 확인하세요.')
    for obs in r['observations']:
        if set(obs)!= {'month','indicator','value','basis','source'} or obs['basis'] not in ('observed','scenario') or not isinstance(obs['source'],str) or not obs['source'].strip():raise ValueError('관측/미래가정 구분과 출처가 필요합니다.')
        if not isinstance(obs['indicator'],str) or not obs['indicator'].strip():raise ValueError('성과 지표 이름을 명시하세요.')
        _num(obs['month'],'성과 확인 월',0,n-1,True);_num(obs['value'],'성과 지표',-1e15,1e15)
        if obs['basis']=='observed' and obs['month']>=r['frozen_months']:raise ValueError('미래 월의 성과는 실측이 아니라 시나리오로 표시해야 합니다.')
    rules=sorted(r['rules'],key=lambda a:a.get('at_month',-1))
    for rule in rules:
        if set(rule)!= {'at_month','from_month','indicator','operator','threshold','budget_multiplier'} or rule['operator'] not in ('lt','ge'):raise ValueError('조건부 예산 규칙의 입력을 확인하세요.')
        if not isinstance(rule['indicator'],str) or not rule['indicator'].strip():raise ValueError('성과 규칙의 지표 이름을 명시하세요.')
        at=int(_num(rule['at_month'],'분기 판단 월',0,n-2,True));start=int(_num(rule['from_month'],'후속 예산 변경 월',at+1,n-1,True))
        if start<r['frozen_months']:raise ValueError('성과 분기로 확정된 과거 예산을 다시 쓰지 않습니다.')
        _num(rule['threshold'],'성과 기준',-1e15,1e15);_num(rule['budget_multiplier'],'예산 배수',0,10)
        matched=[o for o in r['observations'] if o['indicator']==rule['indicator'] and o['month']==at]
        if len(matched)!=1:raise ValueError('성과 분기에는 해당 판단 월의 관측값 또는 명시적인 미래 가정값이 하나 필요합니다. 미래 성공/실패를 관측으로 만들지 않습니다.')
        obs=matched[0];triggered=obs['value']<rule['threshold'] if rule['operator']=='lt' else obs['value']>=rule['threshold']
        if triggered:budget[start:]=np.floor(budget[start:]*rule['budget_multiplier'])
        events.append(dict(**rule,value=obs['value'],basis=obs['basis'],source=obs['source'],triggered=triggered))
    return budget,events

def _cohort(p,order,n,clock,cases,existing=None):
    """Per unit cost/effect tensors; no effect before commissioning or effect lag."""
    commissioned=order+p['lead_months'] if existing is None else -existing['age_months']
    cost=np.zeros(n);oper=np.zeros(n);effects=np.zeros((len(cases),len(SPECIES),n));known=np.zeros((len(cases),len(SPECIES)),dtype=bool)
    if existing is None:cost[order]=p['capex_krw'][order]
    used=0. if existing is None else existing['activity_used']
    for ci,c in enumerate(cases):
        for si,s in enumerate(SPECIES):known[ci,si]=p['effects_annual_kg'][c].get(s) is not None
    for t in range(n):
        age=t-commissioned
        if age<0 or age>=p['life_months']:continue
        duty=p['duty'][t];oper[t]=p['opex_krw'][t]*duty;cost[t]+=oper[t]
        activity_ratio=1.
        if 'monthly_effects_kg' in p:
            activity=p['monthly_activity'][t]*duty;available=max(0,p['activity_limit']-used)
            actual=min(available,activity);used+=actual;activity_ratio=0 if activity==0 else actual/activity
        effect_age=age-p['lag_months']
        if effect_age<0:continue
        ramp=1. if p['ramp_months']==0 else -math.expm1(-(effect_age+1)/p['ramp_months'])
        multiplier=duty*ramp*(1-p['decay_annual'])**(age/12)*activity_ratio
        for ci,c in enumerate(cases):
            for si,s in enumerate(SPECIES):
                if not known[ci,si]:continue
                base=p['effects_annual_kg'][c][s]*p['seasonal_weights'][int(clock[t][-2:])-1]
                if 'monthly_effects_kg' in p:
                    values=p['monthly_effects_kg'][c].get(s)
                    if values is None:continue
                    base=values[t]
                effects[ci,si,t]=base*multiplier
    return cost,oper,effects,known

def _matrices(r,*,cohort=_cohort):
    n=r['months'];clock=months(r['start'],n);policies=r['policies'];cases=sorted(policies[0]['effects_annual_kg']);count=n*len(policies)
    costs=np.zeros((n,count));op=np.zeros_like(costs);effects=np.zeros((len(cases),len(SPECIES),n,count));known=[];fixedcost=np.zeros(n);fixedop=np.zeros(n);fixedeffect=np.zeros((len(cases),len(SPECIES),n));fixedknown=[];bounds=[]
    for pi,p in enumerate(policies):
        policy_known=None
        for t in range(n):
            j=pi*n+t;c,o,e,k=cohort(p,t,n,clock,cases);costs[:,j]=c;op[:,j]=o;effects[:,:,:,j]=e;policy_known=k
            limit=math.floor(p['capacity'][t]*p['participation'][t]+1e-10)
            value=p['orders'][t];bounds.append((0,limit) if value is None else (value,value))
        known.append(policy_known)
        for old in p['existing']:
            c,o,e,k=cohort(p,0,n,clock,cases,old);q=old['quantity'];fixedcost+=c*q;fixedop+=o*q;fixedeffect+=e*q
            if q:fixedknown.append(k)
    return dict(n=n,clock=clock,cases=cases,costs=costs,op=op,effects=effects,known=known,fixedcost=fixedcost,fixedop=fixedop,fixedeffect=fixedeffect,fixedknown=fixedknown,bounds=bounds,cohort=cohort)

def target_window(target):
    """The exact month slice for both optimization and the calculation ledger."""
    end=target['month']+1
    lengths={'cumulative':end,'monthly':1,'yearly':12}
    return slice(end-lengths[target['kind']],end)


def _constraints(r,m,budget):
    n=m['n'];nv=len(m['bounds']);rows=[];low=[];high=[]
    def add(row,lo=-np.inf,hi=np.inf):rows.append(row);low.append(lo);high.append(hi)
    for t in range(n):
        first=0 if r['carryover'] else t//r['budget_period_months']*r['budget_period_months']
        add(m['costs'][first:t+1].sum(axis=0),hi=budget[first:t+1].sum()-m['fixedcost'][first:t+1].sum())
    for pi,p in enumerate(r['policies']):
        row=np.zeros(nv);row[pi*n:(pi+1)*n]=1;add(row,hi=p['stock'])
    for target in r['targets']:
        si=SPECIES.index(target['species']);window=target_window(target)
        for ci in range(len(m['cases'])):
            add(m['effects'][ci,si,window].sum(axis=0),lo=target['minimum_kg']-m['fixedeffect'][ci,si,window].sum())
    for bound in r['source_limits']:
        si=SPECIES.index(bound['species']);selected=[pi for pi,p in enumerate(r['policies']) if p['pool']==bound['pool']]
        for ci in range(len(m['cases'])):
            for t in range(n):
                row=np.zeros(nv)
                for pi in selected:row[pi*n:(pi+1)*n]=np.maximum(0,m['effects'][ci,si,t,pi*n:(pi+1)*n])
                existing=0.
                for pi in selected:
                    p=r['policies'][pi]
                    for old in p['existing']:
                        _,_,e,_=m.get('cohort',_cohort)(p,0,n,m['clock'],m['cases'],old);existing+=max(0,e[ci,si,t])*old['quantity']
                add(row,hi=bound['monthly_kg'][t]-existing)
    return rows,low,high

def _solve(r,m,budget):
    n=m['n'];nv=len(m['bounds']);ci=len(m['cases']);si=SPECIES.index(r['goal'])
    for p in r['policies']:
        if any(q is not None and q>math.floor(cap*uptake+1e-10) for q,cap,uptake in zip(p['orders'],p['capacity'],p['participation'])):
            return None,dict(status='infeasible',reason='fixed_orders_exceed_declared_delivery',solver_status=2)
    required=({r['goal']} if r['mode']=='max_reduction' else set())|{t['species'] for t in r['targets']}
    for pi,p in enumerate(r['policies']):
        if p['stock']==0 and not any(e['quantity'] for e in p['existing']):continue
        for s in required:
            if not all(m['known'][pi][:,SPECIES.index(s)]):raise ValueError(p['name']+'의 '+s+' 효과 근거가 없어 이 목표의 최적화·충족 판정을 할 수 없습니다.')
    rows,lo,hi=_constraints(r,m,budget);discount=np.array([(1+r['discount_rate'])**(-t/12) for t in range(n)])
    c=discount@m['costs'];bounds=m['bounds']
    robust=r['mode']=='max_reduction'
    if robust:
        rows=[np.r_[row,0.] for row in rows]
        for case in range(ci):rows.append(np.r_[-m['effects'][case,si].sum(axis=0),1.]);lo.append(-np.inf);hi.append(m['fixedeffect'][case,si].sum())
        objective=np.r_[np.zeros(nv),-1.];bounds=[*bounds,(-np.inf,np.inf)]
    else:objective=c
    def run(obj,rs,ls,hs):
        return run_milp(milp,obj,integrality=np.r_[np.ones(nv),0] if robust else np.ones(nv),
            bounds=Bounds(*np.array(bounds).T),constraints=LinearConstraint(csr_matrix(np.array(rs)),np.array(ls),np.array(hs)),options={'time_limit':15.,'mip_rel_gap':0.})
    out=run(objective,rows,lo,hi)
    if out.status!=0 or out.x is None:return None,dict(status='infeasible' if out.status==2 else 'not_proven',solver_status=int(out.status))
    if robust:
        optimal=float(out.x[-1]);rows.append(np.r_[np.zeros(nv),1.]);lo.append(optimal-max(1e-6,abs(optimal)*1e-8));hi.append(np.inf)
        secondary=run(np.r_[c,0],rows,lo,hi)
        if secondary.status==0 and secondary.x is not None:out=secondary
    q=np.rint(out.x[:nv]).astype(int)
    return q,dict(status='optimal_within_declared_model',method='robust_cohort_milp',mip_gap=float(out.mip_gap),objective='worst_case_cumulative_'+r['goal'] if robust else 'discounted_declared_cost')

def _adaptive_solve(r,m,budget,events):
    if not events:return _solve(r,m,budget)
    # Decide the prefix before seeing the simulated observation. At each
    # checkpoint, fix all committed past orders, then solve only the remaining
    # horizon with that observation's budget. Two future branches therefore
    # cannot choose different pre-observation installations (no foresight).
    staged=deepcopy(r);current=np.array(r['budget_krw'],dtype=float);stages=[]
    q,solver=_solve(staged,m,current)
    stages.append(dict(known_through_month=r['frozen_months']-1,status=solver['status']))
    for event in events:
        cutoff=event['at_month']+1
        previous=q
        if previous is None:previous=np.array([0 if v is None else v for p in staged['policies'] for v in p['orders']],dtype=int)
        for pi,p in enumerate(staged['policies']):
            for t in range(cutoff):p['orders'][t]=int(previous[pi*m['n']+t])
        staged['frozen_months']=max(staged['frozen_months'],cutoff)
        if event['triggered']:current[event['from_month']:]=np.floor(current[event['from_month']:]*event['budget_multiplier'])
        stage_matrix=_matrices(staged,cohort=m.get('cohort',_cohort));q,solver=_solve(staged,stage_matrix,current)
        stages.append(dict(known_through_month=event['at_month'],status=solver['status'],observation_basis=event['basis'],fixed_prefix={p['id']:p['orders'][:cutoff] for p in staged['policies']}))
    if q is None:
        # Return committed installations as a diagnostic, never pretend an
        # irreversible order was cancelled to make a reduced budget feasible.
        fixed=np.array([0 if v is None else v for p in staged['policies'] for v in p['orders']],dtype=int)
        return fixed,{**solver,'method':'rolling_horizon_cohort_milp','stages':stages,'remaining_plan_infeasible':True}
    return q,{**solver,'method':'rolling_horizon_cohort_milp','stages':stages}

def assess(request,*,cohort=_cohort):
    r=validate_request(request);budget,events=_budget_rules(r);m=_matrices(r,cohort=cohort);n=m['n'];npoli=len(r['policies'])
    if r['mode']=='evaluate':q=np.array([v for p in r['policies'] for v in p['orders']],dtype=int);solver=dict(status='specified_schedule',method='cohort_simulation')
    else:q,solver=_adaptive_solve(r,m,budget,events)
    diagnostic=q is None or solver.get('remaining_plan_infeasible',False)
    if q is None:q=np.array([0 if v is None else v for p in r['policies'] for v in p['orders']],dtype=int)
    E=np.einsum('cstj,j->cst',m['effects'],q)+m['fixedeffect'];cost=m['costs']@q+m['fixedcost'];op=m['op']@q+m['fixedop']
    used=[pi for pi,p in enumerate(r['policies']) if q[pi*n:(pi+1)*n].sum() or any(e['quantity'] for e in p['existing'])]
    unknown={s:[r['policies'][pi]['name'] for pi in used if not np.all(m['known'][pi][:,si])] for si,s in enumerate(SPECIES)}
    monthly=[];cash=0.;expired=0.;violations=[];cumulative=np.zeros((len(m['cases']),len(SPECIES)))
    for t,month in enumerate(m['clock']):
        if t and not r['carryover'] and t%r['budget_period_months']==0:expired+=max(0,cash);cash=0.
        cash+=budget[t]-cost[t];cumulative+=E[:,:,t]
        effects={s:dict(known_low_kg=float(np.min(E[:,si,t])),known_high_kg=float(np.max(E[:,si,t])),unknown_policies=unknown[s]) for si,s in enumerate(SPECIES)}
        row=dict(month=month,budget_krw=float(budget[t]),spend_krw=float(cost[t]),installation_krw=float(cost[t]-op[t]),operation_krw=float(op[t]),cash_krw=float(cash),expired_krw=float(expired),new_units={p['id']:int(q[pi*n+t]) for pi,p in enumerate(r['policies'])},effects=effects,
            cumulative_low_kg={s:None if unknown[s] else float(np.min(cumulative[:,si])) for si,s in enumerate(SPECIES)})
        if cash<-.01:violations.append(dict(month=t,kind='budget',gap_krw=-float(cash)))
        monthly.append(row)
    targets=[]
    for target in r['targets']:
        si=SPECIES.index(target['species']);t=target['month'];window=target_window(target)
        values=E[:,si,window].sum(axis=1)
        value=None if unknown[target['species']] else float(np.min(values))
        status='unknown_effect' if value is None else 'pass' if value+1e-5>=target['minimum_kg'] else 'fail'
        entry=dict(**target,value_kg=value,status=status,gap_kg=None if value is None else max(0,target['minimum_kg']-value))
        if target['kind']=='yearly' and value is not None:
            limiting=int(np.argmin(values))
            entry['scenario_totals_kg']=dict(zip(m['cases'],values.tolist()))
            entry['limiting_case']=m['cases'][limiting]
            entry['monthly_kg']=E[limiting,si,window].tolist()
        targets.append(entry)
        if status!='pass':violations.append(dict(month=t,kind='target',species=target['species'],status=status))
    for pi,p in enumerate(r['policies']):
        orders=q[pi*n:(pi+1)*n]
        if orders.sum()>p['stock']:violations.append(dict(kind='stock',policy=p['id']))
        for t,quantity in enumerate(orders):
            if quantity>math.floor(p['capacity'][t]*p['participation'][t]+1e-10):violations.append(dict(kind='delivery_capacity',policy=p['id'],month=t))
    rows,lo,hi=_constraints(r,m,budget)
    for bound_index,(row,l,h) in enumerate(zip(rows,lo,hi)):
        v=float(row@q)
        if v<l-1e-4 or v>h+1e-4:
            if bound_index>=n+npoli+len(r['targets'])*len(m['cases']):violations.append(dict(kind='shared_source_limit',constraint=bound_index))
    totals={s:dict(low_kg=None if unknown[s] else float(np.min(E[:,si].sum(axis=1))),high_kg=None if unknown[s] else float(np.max(E[:,si].sum(axis=1))),known_component_low_kg=float(np.min(E[:,si].sum(axis=1))),unknown_policies=unknown[s]) for si,s in enumerate(SPECIES)}
    tail=0.;tail_basis=[]
    for pi,p in enumerate(r['policies']):
        for t,quantity in enumerate(q[pi*n:(pi+1)*n]):
            commissioned=t+p['lead_months'];remaining=max(0,commissioned+p['life_months']-max(n,commissioned));tail+=int(quantity)*remaining*p['opex_krw'][-1]*p['duty'][-1]
        for e in p['existing']:tail+=e['quantity']*max(0,p['life_months']-e['age_months']-n)*p['opex_krw'][-1]*p['duty'][-1]
        tail_basis.append(dict(policy=p['id'],monthly_unit_cost_krw=p['opex_krw'][-1],duty=p['duty'][-1],basis='평가창 마지막 단가·가동률 연장 가정'))
    discounted=float(sum(cost[t]/(1+r['discount_rate'])**(t/12) for t in range(n)))
    doc=dict(schema=1,model=VERSION,request=r,status='diagnostic_no_feasible_plan' if diagnostic else 'specified_plan_violates_constraints' if violations else 'conditional_plan',solver=solver,
        orders={p['id']:[int(v) for v in q[pi*n:(pi+1)*n]] for pi,p in enumerate(r['policies'])},monthly=monthly,totals=totals,targets=targets,violations=violations,branch_events=events,
        nominal_spend_krw=float(cost.sum()),discounted_spend_krw=discounted,tail_operation_krw=float(tail),tail_basis=tail_basis,
        scenario_totals={c:{s:None if unknown[s] else float(E[ci,si].sum()) for si,s in enumerate(SPECIES)} for ci,c in enumerate(m['cases'])},conditions=LIMITS,
        observation_used_as_causal_effect=False,inventory_verified=False)
    doc['seal']=fingerprint(doc);return doc

def validate(doc):
    plain=deepcopy(doc);seal=plain.pop('seal',None)
    if doc.get('model')!=VERSION or fingerprint(plain)!=seal:raise ValueError('기간별 정책 계산 기록이 변경되었습니다.')
    if assess(doc['request'])!=doc:raise ValueError('기간별 정책의 입력·월별 원장·재계산이 다릅니다.')
    return doc
