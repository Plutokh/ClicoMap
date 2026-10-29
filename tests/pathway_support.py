"""Synthetic contracts: no numeric fixture is represented as domestic evidence."""
from copy import deepcopy

def policy(n=24,**updates):
    p=dict(id='facility',name='합성 설비',domain='test',pool='independent_source',stock=100,
      capacity=[5]*n,participation=[1.]*n,capex_krw=[10000]*n,opex_krw=[100]*n,duty=[1.]*n,
      orders=[None]*n,existing=[],lead_months=0,lag_months=0,ramp_months=0.,life_months=36,decay_annual=0.,
      seasonal_weights=[1/12]*12,effects_annual_kg={'nominal':{'NOx':120.,'PM2.5':12.,'SOx':-6.},'low':{'NOx':60.,'PM2.5':6.,'SOx':-6.}},
      effect_basis='합성 시험값·실측 아님',cost_basis='합성 단가·실제 사업비 아님')
    return deepcopy(p|updates)

def request(n=24,**updates):
    r=dict(schema=1,region='11680',region_name='서울특별시 강남구 · 합성 검증',start='2027-01',months=n,mode='max_reduction',goal='NOx',budget_krw=[100000 if t%12==0 else 0 for t in range(n)],carryover=True,
      budget_period_months=12,discount_rate=.045,policies=[policy(n)],targets=[],rules=[],observations=[],frozen_months=0,cost_scope='project_cost',source_limits=[],provenance={'kind':'synthetic','sources':[]})
    return deepcopy(r|updates)
