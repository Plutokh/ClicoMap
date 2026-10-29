"""128 distinct contract adaptations of predeclared questions; all data synthetic."""
from copy import deepcopy
from pathlib import Path
import json
from pathway_support import request,policy

CASES=json.loads((Path(__file__).resolve().parents[1]/'data/policy_journeys/2026-10-29/complex_pathways.json').read_text('utf-8'))['cases']
DOMAINS=['heating','transport','industry','port','road_dust','cooking','agriculture','municipal_mix']

def contract(case):
    i=case['variant'];g=case['category'];n=36
    species='NH3' if i==6 else 'PM2.5' if i in (2,4,5) else 'NOx'
    effects={'low':{species:60.,'NOx':60.,'SOx':-3.,'PM2.5':6.},'nominal':{species:120.,'NOx':120.,'SOx':-3.,'PM2.5':12.}}
    # Agriculture's own NH3 response, never borrowed from a bus source.
    if i==6:effects['low']['NH3']=60.;effects['nominal']['NH3']=120.
    p=policy(n,name='합성 '+DOMAINS[i]+' 사업',domain=DOMAINS[i],effects_annual_kg=effects,stock=10+i,
      lead_months=i%3,life_months=48+i*3,opex_krw=[50+i*5]*n,capacity=[1+i%4]*n)
    r=request(n,policies=[p],goal=species,budget_krw=[60000 if t%12==0 else 0 for t in range(n)])
    p=r['policies'][0]
    if g=='staged_budget':r['budget_krw']=[(30000+30000*(t//12)+i*1000) if t%12==0 else 0 for t in range(n)]
    elif g=='budget_cuts':r['budget_krw']=[max(0,90000-35000*(t//12)-i*500) if t%12==0 else 0 for t in range(n)]
    elif g=='installation_delay':p['lead_months']=1+i*2
    elif g=='effect_lag_ramp':p.update(lag_months=i%4+1,ramp_months=float(i+1))
    elif g=='uptake_capacity':p.update(participation=[min(1,.3+.02*t+i*.01) for t in range(n)],capacity=[3+i%4]*n)
    elif g=='operation_maintenance':p['opex_krw']=[200+30*(t//12)+i*10 for t in range(n)]
    elif g=='lifetime_decay':p.update(life_months=12+i*3,decay_annual=.02*(i+1))
    elif g=='seasonality':
        p['seasonal_weights']=[v/24 for v in [4,3,2,1,1,1,1,1,1,2,3,4]]
        if i==4:p['duty']=[0. if t%12 in (0,1,11) else 1. for t in range(n)]
    elif g=='carryover':r.update(carryover=i%2==0,budget_krw=[6000+i*100 if t%12==0 else 0 for t in range(n)])
    elif g=='joint_species':
        if i==7:
            p['effects_annual_kg']['nominal'][species]=None;p['effects_annual_kg']['low'][species]=None
            r.update(mode='evaluate');p['orders']=[1]+[0]*(n-1)
        else:r['targets']=[dict(month=35,species='SOx',minimum_kg=0,kind='cumulative')]
    elif g=='observation_rules':
        r['rules']=[dict(at_month=11,from_month=12,indicator='measured_performance',operator='lt',threshold=100,budget_multiplier=2 if i%2==0 else .5)]
        r['observations']=[dict(month=11,indicator='measured_performance',value=50 if i<4 else 150,basis='scenario',source='합성 성공/실패 미래 입력; 예측 아님')]
    elif g=='frozen_past':
        r['frozen_months']=12;p['orders']=[1]+[0]*11+[None]*(n-12);p['existing']=[dict(quantity=2,age_months=i+6,activity_used=0)]
    elif g=='targets_deadlines':
        r['targets']=[dict(month=11+i,species=species,minimum_kg=100000 if i==7 else 20+i*5,kind='monthly' if i==4 else 'cumulative')]
        if i%2==0:r['mode']='min_cost'
    elif g=='prices_discount':
        p['capex_krw']=[int(10000*(1.03+i*.01)**(t//12)) for t in range(n)];r['discount_rate']=i*.01
    elif g=='uncertainty_overlap':
        second=deepcopy(p);second.update(id='second',name=p['name']+' 별도 수단',pool=p['pool'])
        r['policies'].append(second)
        r['source_limits']=[dict(pool=p['pool'],species=s,monthly_kg=[30 if s==species else 200]*n) for s in p['effects_annual_kg']['low']]
    elif g=='multi_policy':
        second=deepcopy(p);second.update(id='second',name='합성 장기 대안',pool='independent_second',lead_months=6+i,lag_months=2,ramp_months=4.,capex_krw=[15000]*n)
        r['policies'].append(second)
    return r
