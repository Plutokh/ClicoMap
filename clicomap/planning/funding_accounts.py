"""Explicit account eligibility, expiry and monthly payment conservation."""
from copy import deepcopy
import re
import numpy as np
from . import policy_pathways as v1


def validate(request):
    n=request['months'];funds=request.get('funds');policies={p['id'] for p in request['policies']}
    if not isinstance(funds,list) or not 1<=len(funds)<=16:raise ValueError('재원 계정은1~16개를 명시하세요.')
    ids=[]
    for fund in funds:
        if not isinstance(fund,dict) or set(fund)!= {'id','name','policy','grants_krw','fixed_payments_krw','expiry_months','basis'}:raise ValueError('계정의 이름·대상 정책·월별 교부금·확정 지급·소멸 월·근거를 명시하세요.')
        if not isinstance(fund['id'],str) or not re.fullmatch(r'[A-Za-z0-9_]{1,64}',fund['id']):raise ValueError('계정 식별자를 확인하세요.')
        if any(not isinstance(fund[k],str) or not fund[k].strip() for k in ('name','basis')):raise ValueError('계정 이름과 교부·이월 근거를 명시하세요.')
        ids.append(fund['id'])
        if fund['policy'] is not None and (not isinstance(fund['policy'],str) or fund['policy'] not in policies):raise ValueError('용도별 재원에 해당하는 정책이 없습니다.')
        v1._series(fund['grants_krw'],n,'계정별 월 교부액',integer=True)
        fixed=fund['fixed_payments_krw']
        if not isinstance(fixed,list) or len(fixed)!=n:raise ValueError('계정별 확정 지급 표의 길이를 확인하세요.')
        for t,value in enumerate(fixed):
            if value is None:
                if t<request['frozen_months']:raise ValueError('확정된 과거에는 계정별 지급 내역이 필요합니다. 과거 지급처를 미래 가정으로 재배분하지 않습니다.')
            else:v1._num(value,'계정별 확정 지급')
        expiry=fund['expiry_months']
        if not isinstance(expiry,list) or any(type(t) is not int or not 0<=t<n for t in expiry) or expiry!=sorted(set(expiry)):raise ValueError('계정 소멸 월은 평가 기간 안의 중복 없는 오름차순 월차입니다.')
    if len(set(ids))!=len(ids):raise ValueError('재원 계정 식별자가 중복됩니다.')
    if [sum(f['grants_krw'][t] for f in funds) for t in range(n)]!=request['budget_krw']:raise ValueError('계정별 교부금 합계가 월별 전체 예산과 같아야 합니다. 용도 배정을 추가 수입으로 합산하지 않습니다.')
    # Validate all observed/scenario records even when no rule uses them.
    plain=deepcopy(request);plain['rules']=[];v1._budget_rules(plain)
    if not isinstance(request['rules'],list):raise ValueError('계정별 성과 규칙은 목록으로 명시하세요.')
    for rule in request['rules']:
        if not isinstance(rule,dict) or 'fund' not in rule or rule['fund'] not in ids:raise ValueError('성과에 따라 예산을 바꿀 재원 계정 하나를 명시하세요. 용도별 교부금을 자동으로 증감하지 않습니다.')
    events(request)


def events(request):
    grants={f['id']:np.array(f['grants_krw'],dtype=float) for f in request['funds']};out=[]
    for fund in request['funds']:
        plain=deepcopy(request);plain['budget_krw']=fund['grants_krw']
        plain['rules']=[{k:v for k,v in r.items() if k!='fund'} for r in request['rules'] if r.get('fund')==fund['id']]
        grants[fund['id']],rows=v1._budget_rules(plain)
        out.extend(dict(**row,fund=fund['id']) for row in rows)
    return grants,sorted(out,key=lambda e:(e['at_month'],e['fund']))


def constraints(r,m,grants,*,frozen_draws=None,gaps=False):
    """Columns are cohort quantities, account payments, optional unpaid costs."""
    n=r['months'];nq=len(m['bounds']);nf=len(r['funds']);size=nq+nf*n+(n if gaps else 0)
    rows=[];low=[];high=[]
    def add(row,lo=-np.inf,hi=np.inf):rows.append(row);low.append(lo);high.append(hi)
    for t in range(n):
        row=np.zeros(size);row[:nq]=m['costs'][t]
        for fi in range(nf):row[nq+fi*n+t]=-1
        if gaps:row[nq+nf*n+t]=-1
        add(row,-m['fixedcost'][t],-m['fixedcost'][t])
    # All restricted accounts for a policy together can pay at most its costs.
    # Common accounts cover the residual; another policy cannot use this cash.
    for pi,p in enumerate(r['policies']):
        selected=[fi for fi,f in enumerate(r['funds']) if f['policy']==p['id']]
        if not selected:continue
        for t in range(n):
            row=np.zeros(size);row[pi*n:(pi+1)*n]=-m['costs'][t,pi*n:(pi+1)*n]
            for fi in selected:row[nq+fi*n+t]=1
            add(row,hi=m['policy_fixedcosts'][p['id']][t])
    for fi,fund in enumerate(r['funds']):
        first=0
        for t in range(n):
            row=np.zeros(size);row[nq+fi*n+first:nq+fi*n+t+1]=1
            add(row,hi=float(sum(grants[fund['id']][first:t+1])))
            if t in fund['expiry_months']:first=t+1
            if fund['fixed_payments_krw'][t] is not None:
                fixed=np.zeros(size);fixed[nq+fi*n+t]=1
                value=fund['fixed_payments_krw'][t];add(fixed,value,value)
        if frozen_draws is not None:
            for t,value in enumerate(frozen_draws[fi]):
                row=np.zeros(size);row[nq+fi*n+t]=1;add(row,value,value)
    return rows,low,high


def allocation_objective(r,nq,gaps=False):
    """For fixed decisions, prefer payments from the earliest expiring account."""
    n=r['months'];nf=len(r['funds']);obj=np.zeros(nq+nf*n+(n if gaps else 0))
    for fi,fund in enumerate(r['funds']):
        for t in range(n):
            expiry=next((end for end in fund['expiry_months'] if end>=t),n+1)
            obj[nq+fi*n+t]=(expiry+1)*(nf+1)+fi/(nf+1)
    return obj


def ledger(r,grants,draws,costs):
    rows=[];violations=[];n=r['months'];clock=v1.months(r['start'],n)
    for fi,fund in enumerate(r['funds']):
        cash=0.;expired=0.
        for t in range(n):
            paid=float(draws[fi,t]);cash+=float(grants[fund['id']][t])-paid
            if cash<-.01:violations.append(dict(kind='fund_cash',fund=fund['id'],month=t,gap_krw=-cash))
            expiry=max(0.,cash) if t in fund['expiry_months'] else 0.
            cash-=expiry;expired+=expiry
            rows.append(dict(fund=fund['id'],name=fund['name'],policy=fund['policy'],month=clock[t],month_index=t,
                grant_krw=float(grants[fund['id']][t]),payment_krw=paid,cash_krw=0. if abs(cash)<1e-7 else cash,expired_krw=expiry,cumulative_expired_krw=expired))
    paid=np.array(draws).sum(axis=0);gaps=[]
    for t,(expense,payment) in enumerate(zip(costs,paid)):
        gap=float(expense-payment)
        gaps.append(max(0.,gap))
        if abs(gap)>.01:violations.append(dict(kind='unfunded_expense' if gap>0 else 'excess_fund_payment',month=t,gap_krw=abs(gap)))
    return rows,gaps,violations
