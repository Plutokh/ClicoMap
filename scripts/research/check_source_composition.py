"""Verify stated calendars and enumerate the small, synthetic two-month plans."""
from hashlib import sha256
from itertools import product
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.audit_source_composition import DIRECTORY,code,digest,write,effective_protocol


def rank(request,orders):
    """Independent two-month scalar cash/effect oracle, not solver matrices."""
    r=request;p=r['policies'][0];assert r['months']==2 and len(r['policies'])==1
    if sum(orders)>p['stock'] or any(q>int(p['capacity'][i]*p['participation'][i]) for i,q in enumerate(orders)):return None
    assert p['opex_krw']==[0,0] and not any(p.get('fixed_opex_krw',[0,0]))
    funds=r['funds'];cash={f['id']:0. for f in funds};cost=[orders[t]*p['capex_krw'][t] for t in range(2)];paid=[]
    f=r.get('financing',{});rules=f.get('matching',[])
    if rules:assert len(rules)==1 and rules[0]['timing']=='monthly'
    for t in range(2):
        for fund in funds:cash[fund['id']]+=fund['grants_krw'][t]
        draw={key:0. for key in cash}
        if rules:
            for fund in funds:
                amount=cost[t]*rules[0]['shares'].get(fund['id'],0)
                if amount>cash[fund['id']]+.001:return None
                draw[fund['id']]=amount
        else:
            left=cost[t]
            ordered=sorted(funds,key=lambda fund:min([v for v in fund['expiry_months'] if v>=t],default=3))
            for fund in ordered:
                amount=min(left,cash[fund['id']]);draw[fund['id']]=amount;left-=amount
            if left>.001:return None
        for fund in funds:
            cash[fund['id']]-=draw[fund['id']]
            if t in fund['expiry_months']:cash[fund['id']]=0.
        paid.append(sum(draw.values()))
    gap=0.
    for target in f.get('minimum_spend',[]):
        assert target['fund'] is None
        gap+=max(0,target['minimum_krw']-sum(paid[target['from_month']:target['through_month']+1]))
    effect=0.
    cohorts=[(None,old['quantity'],-old['age_months']) for old in p['existing']]+[(at,q,at+p['lead_months']) for at,q in enumerate(orders)]
    for order,q,start in cohorts:
        lag=p['lag_months'];ramp=p['ramp_months']
        profiles=[x for x in r.get('cohort_response',[]) if x['policy']==p['id'] and order is not None and x['from_month']<=order]
        if profiles:
            profile=max(profiles,key=lambda x:x['from_month']);lag=profile['lag_months'];ramp=profile['ramp_months']
        for t in range(2):
            age=t-start
            if not 0<=age<p['life_months'] or age<lag:continue
            response=1. if ramp==0 else 1-math.exp(-(age-lag+1)/ramp)
            month=(int(r['start'][-2:])-1+t)%12
            effect+=q*120*p['seasonal_weights'][month]*p['duty'][t]*response*(1-p['decay_annual'])**(age/12)
    return gap,-effect,sum(cost)


def summary(label='release'):
    read=lambda name:json.loads((DIRECTORY/name).read_text(encoding='utf-8'))
    result=read(label+'.json');base=read('baseline.json');protocol=effective_protocol();compat_name='compatibility' if label=='final' else 'compatibility-'+label;compat=read(compat_name+'.json')
    assert result['protocol_sha256']==digest(DIRECTORY/'protocol.json')
    assert result['amendment_sha256']==digest(DIRECTORY/'protocol-amendment.json')
    assert result['code_sha256']==compat['code_sha256']==code()
    assert result['producer_sha256']==digest(ROOT/'scripts/research/audit_source_composition.py')
    assert result['passed_flows']==result['flows']==7 and result['passed_steps']==result['steps']==24
    assert compat['passed_flows']==8 and compat['passed_turns']==54
    assert all(digest(ROOT/path)==value for path,value in compat['sources'].items())
    from clicomap.planning.pathway_service import assess
    from scripts.research.audit_financing_intake import independent_finance
    from scripts.research.audit_cohort_scope import independent_response
    tested=0;finance_error=0.;effect_error=0.
    for case,declared in zip(result['cases'],protocol['cases'],strict=True):
        assert case['id']==declared['id']
        assert [s['expected'] for s in case['steps'][1:]]==declared['turns']
        for step in case['steps']:
            assert not step['errors']
            if 'request' not in step:continue
            r=step['request'];d=assess(r);tested+=1
            assert d['orders']==step['orders'] and d['fund_ledger']==step['fund_ledger'] and d['status']==step['status']
            assert d['nominal_spend_krw']==step['payment_krw'] and d.get('minimum_spend_ledger',[])==step['minimum']
            finance_error=max(finance_error,independent_finance(d));effect_error=max(effect_error,independent_response(d))
            candidates=[x for q in product(range(3),repeat=2) if (x:=rank(r,q)) is not None]
            q=step['orders']['facility'];actual=rank(r,q)
            assert actual is not None and all(abs(a-b)<.001 for a,b in zip(actual,min(candidates))),'Independent exhaustive optimum differs'
            state=r['provenance']['conversation_source_funding'];clock=['2026-10','2026-11']
            for fund in r['funds']:
                key=fund['id'].removeprefix('source_')
                assert fund['grants_krw']==[state['grants'][key].get(at,0) for at in clock]
                expiry=state.get('expiry_calendar',{}).get(key,[] if state['expiry'][key] is None else [state['expiry'][key]])
                assert fund['expiry_months']==[clock.index(at) for at in expiry]
    engines={}
    for name in ('policy_pathways','policy_pathways_v2','policy_pathways_v3','policy_pathways_v4','policy_pathways_v5','financing_contracts','financing_constraints','funding_accounts'):
        path='clicomap/planning/'+name+'.py';old=subprocess.check_output(['git','show','ad0e013:'+path],cwd=ROOT)
        assert sha256(old).hexdigest()==digest(ROOT/path);engines[path]=digest(ROOT/path)
    return dict(version='source_composition_verified_v1',baseline_passed_steps=base['passed_steps'],steps=24,flows=7,numerical_results=tested,
      exact_legacy_flows=8,exact_legacy_turns=54,independent_scalar_optima=True,maximum_finance_residual_krw=finance_error,maximum_effect_roundoff_kg=effect_error,unchanged_engines=engines,
      files={name:digest(DIRECTORY/name) for name in ('protocol.json','protocol-amendment.json','baseline.json','before.json','first-fix.json',label+'.json',compat_name+'.json')},
      scope='Declared condition preservation plus synthetic two-month cash/NOx exhaustive arithmetic. Exact previous16 finance ledgers/seals. Not live LLM or observed field-effect/prediction accuracy.')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=('build','check'));parser.add_argument('--label',default='release');a=parser.parse_args();value=summary(a.label);name='summary.json' if a.label=='final' else a.label+'-summary.json'
    if a.mode=='build':write(DIRECTORY/name,value)
    else:
        assert json.loads((DIRECTORY/name).read_text(encoding='utf-8'))==value
        manifest=json.loads((DIRECTORY/'artifacts.json').read_text(encoding='utf-8'));assert all(digest(DIRECTORY/path)==h for path,h in manifest.items())
    print('Source calendars, scalar optima, legacy ledgers and engine identities PASS',flush=True)
