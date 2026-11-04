"""Replay a registered local conversation corpus; never fit or call an LLM."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/question_audit/2026-11-05'
from clicomap.planning.documents import fingerprint


def resources():
    from clicomap.data_access.policy_portfolio import load_portfolio
    from clicomap.data_access.seasonal_activity import load_seasonal_activity
    geo=json.loads((ROOT/'clicomap/data/static/sgg.geojson').read_text(encoding='utf-8'))
    regions=[dict(code=f['properties']['sgg_code'],name=f['properties']['sido_name']+' '+f['properties']['sgg_short_name']) for f in geo['features']]
    return dict(regions=regions,portfolio=load_portfolio(),seasonal=load_seasonal_activity())


def independent_costs(result):
    if result['kind']!='pathway':return
    d=result['document'];r=d['request'];n=r['months'];cost=[0.]*n
    for p in r['policies']:
        for order,quantity in enumerate(d['orders'][p['id']]):
            cost[order]+=quantity*p['capex_krw'][order]
            for t in range(order+p['lead_months'],min(n,order+p['lead_months']+p['life_months'])):
                cost[t]+=quantity*(p['opex_krw'][t]*p['duty'][t]+p.get('fixed_opex_krw',[0.]*n)[t])
        for old in p['existing']:
            for t in range(min(n,max(0,p['life_months']-old['age_months']))):
                cost[t]+=old['quantity']*(p['opex_krw'][t]*p['duty'][t]+p.get('fixed_opex_krw',[0.]*n)[t])
    for t,expected in enumerate(cost):
        if abs(expected-d['monthly'][t]['spend_krw'])>.01:raise AssertionError('Independent cohort bill differs at month'+str(t))
    if abs(sum(cost)-d['nominal_spend_krw'])>.01:raise AssertionError('Independent total bill differs')


def check(s,expected,previous):
    errors=[];out=s.get('result')
    if expected.get('no_result') and out:errors.append('A result was returned while confirmation or scope guidance was expected')
    if 'result' in expected and (out or {}).get('kind')!=expected['result']:errors.append('Expected result '+expected['result'])
    if 'route' in expected and s.get('route')!=expected['route']:errors.append('Expected route '+expected['route'])
    if out and out.get('kind')=='pathway':
        d=out['document'];r=d['request'];ps={p['id']:p for p in r['policies']}
        for key in ('schema','start','months'):
            if key in expected and r[key]!=expected[key]:errors.append('Request '+key+' differs')
        if 'budgets' in expected and r['budget_krw'][::12]!=expected['budgets']:errors.append('Annual grants differ')
        for pid,fields in expected.get('policy',{}).items():
            for field,value in fields.items():
                if ps.get(pid,{}).get(field)!=value:errors.append(pid+'.'+field+' differs')
        if 'preserve_orders_before' in expected and previous:
            cutoff=expected['preserve_orders_before']
            for pid,q in previous['document']['orders'].items():
                if d['orders'][pid][:cutoff]!=q[:cutoff]:errors.append('Past committed orders changed')
    return errors


def run(label):
    from clicomap.assistant.conversation import respond,exports
    from clicomap.assistant.conversation_models import validate_result
    import clicomap.assistant.provider as provider
    def forbidden(*args,**kwargs):raise AssertionError('LLM calls are forbidden in local contract audit')
    provider.request_json=forbidden
    protocol_path=DIRECTORY/'protocol.json';protocol=json.loads(protocol_path.read_text(encoding='utf-8'));data=resources();flows=[]
    def sources():return {str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'clicomap').rglob('*.py'))}
    code=sources()
    destination=DIRECTORY/(label+'.json')
    if destination.exists():raise FileExistsError('Preserve earlier audit results')
    for case in protocol['cases']:
        state=None;previous=None;turns=[]
        for step in case['turns']:
            started=perf_counter();errors=[]
            try:
                state=respond(state,step['text'],data,today='2026-11-05',use_llm=False)
                errors=check(state,step['checks'],previous)
                out=state.get('result')
                if out:
                    validate_result(out);independent_costs(out)
                    if json.loads(exports(out)['json'])!=out:raise AssertionError('Export differs from displayed result')
                    previous=deepcopy(out)
                answer=out['summary'] if out else (state.get('clarification') or {}).get('prompt','')
                record=dict(text=step['text'],expected=step['checks'],route=state.get('route'),kind=(out or {}).get('kind'),
                    answer=answer,result_seal=(out or {}).get('seal'),errors=errors)
                if (out or {}).get('kind')=='forecast_review':
                    d=out['document'];record['forecast_review']=dict(region=d['region'],start=d['start'],end=d['end'],pairs=d['pairs'],
                        missing_pairs=d['missing_pairs'],scores=d['scores'],lineage_fingerprint=fingerprint(d['lineage']))
            except Exception as exc:
                record=dict(text=step['text'],expected=step['checks'],errors=[type(exc).__name__+': '+str(exc)])
            record['elapsed_ms']=1000*(perf_counter()-started);turns.append(record)
        flows.append(dict(id=case['id'],category=case['category'],passed=all(not t['errors'] for t in turns),turns=turns))
        print(case['id'], 'PASS' if flows[-1]['passed'] else 'FAIL',flush=True)
    all_turns=[t for f in flows for t in f['turns']]
    if sources()!=code:raise RuntimeError('Production code changed during audit; do not claim this run as final verification')
    result=dict(version=protocol['version'],label=label,protocol_sha256=sha256(protocol_path.read_bytes()).hexdigest(),code_sha256=code,
        flows=len(flows),passed_flows=sum(f['passed'] for f in flows),turns=len(all_turns),passed_turns=sum(not t['errors'] for t in all_turns),
        has_result=sum(t.get('kind') is not None for t in all_turns),
        scope='Local interpretation, confirmed inputs, independent cost bills, result replay/export. Not an LLM accuracy percentage or observed policy-effect validation.',cases=flows)
    destination.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({k:result[k] for k in ('label','flows','passed_flows','turns','passed_turns','has_result')}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--label',required=True);run(parser.parse_args().label)
