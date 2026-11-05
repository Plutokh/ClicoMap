"""Small synthetic accounts; no amount is represented as an observed budget."""
from copy import deepcopy
from pathway_support import request,policy
from clicomap.planning.policy_pathways_v3 import promote


def fund(fid,grants,policy_id=None,expiry=None,fixed=None):
    return dict(id=fid,name=fid+' 합성 계정',policy=policy_id,grants_krw=list(grants),expiry_months=list(expiry or []),
        fixed_payments_krw=list(fixed) if fixed is not None else [None]*len(grants),basis='합성 재정 시나리오 · 실제 교부·집행 관측 아님')


def two(n=2,**changes):
    ps=[policy(n,id=pid,name=pid,pool=pid,capacity=[3]*n,capex_krw=[10]*n,opex_krw=[0]*n,life_months=2,
        effects_annual_kg={'one':{'NOx':effect}}) for pid,effect in [('a',120.),('b',0.)]]
    r=promote(request(n,policies=ps,budget_krw=[30,20] if n==2 else [20 if t%2==0 else 0 for t in range(n)],discount_rate=0))
    r['funds']=[fund('a',[20,0],'a'),fund('b',[10,0],'b'),fund('shared',[0,20])] if n==2 else [fund('shared',[10 if t%2==0 else 0 for t in range(n)]),fund('b',[10 if t%2==0 else 0 for t in range(n)],'b')]
    r.update(deepcopy(changes));return r
