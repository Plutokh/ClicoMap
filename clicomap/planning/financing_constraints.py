"""Sparse cash/cost allocation, explicit matching, and actual-payment minima."""
from collections import defaultdict

import numpy as np
from scipy.sparse import csr_matrix

from . import funding_accounts as accounts
from . import policy_pathways_v2 as v2
from . import policy_pathways_v3 as v3
from .financing_contracts import COMPONENTS,is_payment_split,legacy,matching_groups


class Rows:
    def __init__(self,size):self.size=size;self.rows=[];self.cols=[];self.data=[];self.low=[];self.high=[]
    def add(self,values,low=-np.inf,high=np.inf):
        index=len(self.low)
        if not isinstance(values,dict):values={int(j):float(values[j]) for j in np.flatnonzero(values)}
        for j,value in values.items():
            if value:self.rows.append(index);self.cols.append(j);self.data.append(value)
        self.low.append(low);self.high.append(high)
    def matrix(self):return csr_matrix((self.data,(self.rows,self.cols)),shape=(len(self.low),self.size))


def layout(r,*,diagnostic=False,soft_minimum=False):
    n=r['months'];nq=len(r['policies'])*n;nf=len(r['funds']);size=nq+nf*n+(n if diagnostic else 0)
    y={}
    for fi,fund in enumerate(r['funds']):
        for pi,p in enumerate(r['policies']):
            if p['id'] not in r['financing']['eligibility'][fund['id']]:continue
            for ci,component in enumerate(COMPONENTS):
                if component not in r['financing']['eligible_components'][fund['id']]:continue
                for t in range(n):y[fi,pi,ci,t]=size;size+=1
    unpaid={}
    if diagnostic:
        for pi in range(len(r['policies'])):
            for ci in range(3):
                for t in range(n):unpaid[pi,ci,t]=size;size+=1
    slack={}
    if soft_minimum:
        for i in range(len(r['financing']['minimum_spend'])):slack[i]=size;size+=1
    return dict(size=size,nq=nq,n=n,nf=nf,y=y,unpaid=unpaid,slack=slack,diagnostic=diagnostic)


def system(r,m,grants,components,*,diagnostic=False,soft_minimum=False,physical=True,frozen_payments=None,frozen_allocations=None):
    a,b=components;l=layout(r,diagnostic=diagnostic,soft_minimum=soft_minimum);n=l['n'];nq=l['nq'];rows=Rows(l['size'])
    if physical:
        base,low,high=v2._constraints(v3._legacy(legacy(r)),m,np.asarray(r['budget_krw'],dtype=float))
        for row,lo,hi in zip(base[n:],low[n:],high[n:]):rows.add(row,lo,hi)
    finance,low,high=accounts.constraints(legacy(r),m,grants,frozen_draws=frozen_payments,gaps=diagnostic)
    for row,lo,hi in zip(finance,low,high):rows.add(row,lo,hi)
    by_cost=defaultdict(list);by_fund_month=defaultdict(list)
    for key,j in l['y'].items():
        fi,pi,ci,t=key;by_cost[pi,ci,t].append(j);by_fund_month[fi,t].append(j)
    for pi in range(len(r['policies'])):
        for ci in range(3):
            for t in range(n):
                values={int(j):-float(a[pi,ci,t,j]) for j in np.flatnonzero(a[pi,ci,t])}
                values.update({j:1. for j in by_cost[pi,ci,t]})
                if diagnostic:values[l['unpaid'][pi,ci,t]]=1.
                rows.add(values,float(b[pi,ci,t]),float(b[pi,ci,t]))
    for fi in range(l['nf']):
        for t in range(n):
            values={nq+fi*n+t:1.};values.update({j:-1. for j in by_fund_month[fi,t]});rows.add(values,0.,0.)
    if diagnostic:
        for t in range(n):
            values={nq+l['nf']*n+t:1.}
            values.update({j:-1. for (pi,ci,at),j in l['unpaid'].items() if at==t});rows.add(values,0.,0.)
    for _,rule,group in matching_groups(r):
        cost=sum((a[pi,ci,t] for pi,ci,t in group),np.zeros(nq));fixed=sum(b[pi,ci,t] for pi,ci,t in group)
        # In a scenario shortfall, each payer may still cover its own share of the required cost.
        independent_shortfall=diagnostic and is_payment_split(rule)
        for fi,fund in enumerate(r['funds']):
            share=rule['shares'].get(fund['id'],0.)
            values={int(j):-float(share*cost[j]) for j in np.flatnonzero(cost)}
            for pi,ci,t in group:
                j=l['y'].get((fi,pi,ci,t))
                if j is not None:values[j]=values.get(j,0.)+1.
                if diagnostic and not independent_shortfall:
                    j=l['unpaid'][pi,ci,t];values[j]=values.get(j,0.)+share
            rows.add(values,-np.inf if independent_shortfall else float(share*fixed),float(share*fixed))
    if not diagnostic or soft_minimum:
        for i,target in enumerate(r['financing']['minimum_spend']):
            values={nq+fi*n+t:1. for fi,fund in enumerate(r['funds']) if target['fund'] in (None,fund['id'])
                    for t in range(target['from_month'],target['through_month']+1)}
            if soft_minimum:values[l['slack'][i]]=1.
            rows.add(values,target['minimum_krw'],np.inf)
    fids=[f['id'] for f in r['funds']];pids=[p['id'] for p in r['policies']]
    for item in r['financing']['fixed_allocations']:
        j=l['y'][fids.index(item['fund']),pids.index(item['policy']),COMPONENTS.index(item['component']),item['month']]
        rows.add({j:1.},item['payment_krw'],item['payment_krw'])
    for key,value in (frozen_allocations or {}).items():rows.add({l['y'][key]:1.},value,value)
    return rows,l


def allocation_objective(r,l):
    obj=np.zeros(l['size']);base=accounts.allocation_objective(legacy(r),l['nq'],gaps=l['diagnostic'])
    obj[:len(base)]=base
    # Smaller than a unit of the aggregate payment priority; these coefficients
    # only select a stable cost breakdown after installation quantities are fixed.
    for rank,j in enumerate(l['y'].values()):obj[j]=(rank+1)/(len(l['y'])+1)**2
    return obj


def ledgers(r,q,x,l,components):
    a,b=components;n=l['n'];nq=l['nq'];clock=v3.v1.months(r['start'],n)
    draws=np.maximum(0.,x[nq:nq+l['nf']*n].reshape(l['nf'],n))
    allocations=[]
    for (fi,pi,ci,t),j in l['y'].items():
        allocations.append(dict(fund=r['funds'][fi]['id'],policy=r['policies'][pi]['id'],component=COMPONENTS[ci],month=t,
                                payment_krw=float(max(0.,x[j])),basis='입력 시나리오의 모형상 비용별 지급 · 실제 회계 관측 아님'))
    matching=[]
    for ri,rule,group in matching_groups(r):
        required=float(sum(a[pi,ci,t]@q+b[pi,ci,t] for pi,ci,t in group))
        paid={fund['id']:float(sum(max(0.,x[j]) for pi,ci,t in group if (j:=l['y'].get((fi,pi,ci,t))) is not None)) for fi,fund in enumerate(r['funds'])}
        total=sum(paid.values());gap=max(0.,required-total)
        share_base=required if is_payment_split(rule) else total
        deviation=max(abs(paid[f['id']]-rule['shares'].get(f['id'],0.)*share_base) for f in r['funds'])
        matching.append(dict(rule=ri,policies=sorted({r['policies'][pi]['id'] for pi,ci,t in group}),components=sorted({COMPONENTS[ci] for pi,ci,t in group}),
            from_month=min(t for pi,ci,t in group),through_month=max(t for pi,ci,t in group),required_cost_krw=required,payment_krw=total,
            unpaid_krw=gap,payments=paid,shares=dict(rule['shares']),maximum_deviation_krw=deviation,
            status='unpaid_required_cost' if gap>.01 else 'share_mismatch' if deviation>.01 else 'not_applicable_zero_cost' if required<=.01 else 'pass'))
    minimum=[]
    for i,target in enumerate(r['financing']['minimum_spend']):
        actual=float(sum(draws[fi,t] for fi,fund in enumerate(r['funds']) if target['fund'] in (None,fund['id'])
                         for t in range(target['from_month'],target['through_month']+1)))
        gap=max(0.,target['minimum_krw']-actual)
        minimum.append(dict(target=i,**target,payment_krw=actual,shortfall_krw=gap,status='shortfall' if gap>.01 else 'pass'))
    return draws,allocations,matching,minimum


def allocation_violations(r,q,x,l,components):
    a,b=components;issues=[];paid_cost=np.zeros_like(b);paid_fund=np.zeros((l['nf'],r['months']))
    for (fi,pi,ci,t),j in l['y'].items():
        value=max(0.,x[j]);paid_cost[pi,ci,t]+=value;paid_fund[fi,t]+=value
    for pi,p in enumerate(r['policies']):
        for ci,component in enumerate(COMPONENTS):
            for t in range(r['months']):
                required=float(a[pi,ci,t]@q+b[pi,ci,t])
                paid=paid_cost[pi,ci,t]
                gap=required-paid
                if abs(gap)>.01:issues.append(dict(kind='unfunded_component' if gap>0 else 'excess_component_payment',policy=p['id'],component=component,month=t,gap_krw=abs(gap)))
    for fi,fund in enumerate(r['funds']):
        for t in range(r['months']):
            actual=max(0.,x[l['nq']+fi*r['months']+t])
            allocated=paid_fund[fi,t]
            if abs(actual-allocated)>.01:issues.append(dict(kind='allocation_link',fund=fund['id'],month=t,gap_krw=abs(actual-allocated)))
    return issues
