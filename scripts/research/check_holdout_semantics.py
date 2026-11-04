"""Additional post-replay review of compiled conditions, beyond route assertions."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.audit_holdout_journeys import DIRECTORY,digest,write


def review():
    receipt=json.loads((DIRECTORY/'final.json').read_text(encoding='utf-8'))
    cases={c['id']:c for c in receipt['cases']};checks=[]
    def record(name,condition):
        assert condition,name
        checks.append(dict(condition=name,passed=True))
    numeric=lambda key:[t for t in cases[key]['turns'] if 'request' in t]
    policies=lambda row:{p['id']:p for p in row['request']['policies']}
    for row in numeric('P01'):
        for pid,months in [('bus',(1,3,5)),('boiler',(2,4))]:
            p=policies(row)[pid]
            record('P01 '+pid+' allowed installation slots retained / '+row['text'],all((c>0)==(i%12+1 in months) for i,c in enumerate(p['capacity'])))
            record('P01 '+pid+' no orders outside selected months / '+row['text'],all(q==0 for i,q in enumerate(row['orders'][pid]) if i%12+1 not in months))
    for row in numeric('P02'):
        ps=policies(row)
        record('P02 boiler participation50% / '+row['text'],ps['boiler']['participation']==[.5]*24)
        record('P02 bus summer duty0% / '+row['text'],ps['bus']['duty']==[0. if i%12 in (5,6,7) else 1. for i in range(24)])
        record('P02 stock30 applies to actual orders / '+row['text'],ps['bus']['stock']==30 and sum(row['orders']['bus'])<=30)
    for row in numeric('P03'):
        p=policies(row)['bus']
        record('P03 existing assets retain declared age/activity / '+row['text'],p['existing'][0]['quantity']==2 and p['existing'][0]['age_months']==1 and p['existing'][0]['activity_used']==0)
        record('P03 existing base lag remains0 / '+row['text'],p['lag_months']==0)
    last=numeric('P03')[-1]['request']['cohort_response']
    record('P03 future new-order ramp2 applies from month14',any(p['policy']=='bus' and p['from_month']==14 and p['ramp_months']==2 and p['lag_months']==6 for p in last))
    a,b=numeric('P04')
    record('P04 updated future performance preserves first12 committed orders',all(a['orders'][pid][:12]==b['orders'][pid][:12] for pid in a['orders']))
    record('P04 failed versus passed performance branch changes total available spending',a['cost_krw']<2_000_000_000 and b['cost_krw']>2_000_000_000)
    rows=numeric('P05');limits=rows[0]['request']['policy_spend_limits']
    record('P05 first-year spending caps8억/2억 retained',[(x['policy'],x['from_month'],x['through_month'],x['ceiling_krw']) for x in limits]==[('bus',0,11,800_000_000),('boiler',0,11,200_000_000)])
    for row in rows[1:]:
        record('P05 fixed fee10000 every month / '+row['text'],policies(row)['boiler']['fixed_opex_krw']==[10000]*24)
        record('P05 caps retained after fee/delay / '+row['text'],row['request']['policy_spend_limits']==limits)
    row=numeric('P06')[-1]
    record('P06 corrected March duty80% only',policies(row)['boiler']['duty']==[.8 if i==2 else 1. for i in range(24)])
    record('P06 grants remain10억/20억',row['request']['budget_krw']==[1_000_000_000 if i==0 else 2_000_000_000 if i==12 else 0 for i in range(24)])
    for key in ('P07','P08'):
        record(key+' unsupported constraints never produce an implicit relaxed optimum',all(t.get('kind') is None for t in cases[key]['turns']))
    return dict(version='posthoc_compiled_condition_review_v1',receipt_sha256=digest(DIRECTORY/'final.json'),
      scope='Additional post-replay condition assertions derived from the written questions. Not part of the preregistered74-turn success criterion and not empirical policy validation.',checks=checks)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=('build','check'));a=parser.parse_args();result=review();path=DIRECTORY/'conditions-review.json'
    if a.mode=='build':write(path,result)
    else:assert json.loads(path.read_text(encoding='utf-8'))==result
    print('Compiled policy conditions PASS:',len(result['checks']))
