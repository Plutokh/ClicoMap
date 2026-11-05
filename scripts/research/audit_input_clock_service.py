"""Register multi-turn integration targets; retain baseline failures and legacy seals."""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/forecast_input_clock/2026-11-05'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


def register():
    from scripts.research.input_clock_cases import CASES
    from clicomap.reporting.forecast_review import build
    DIRECTORY.mkdir(parents=True,exist_ok=False)
    save(DIRECTORY/'journey-protocol.json',dict(registered_at=datetime.now(timezone.utc).isoformat(),cases=CASES,
        expected='v3 preserves same target dates, input availability and focus; unknown clocks/models/calendar/thresholds require clarification without dropping valid independent fields.',
        actual_llm_calls=0,model_parameter_updates=False,default_forecast_changed=False,
        producer_sha256=digest(__file__),cases_sha256=digest(ROOT/'scripts/research/input_clock_cases.py')))
    legacy=[]
    for region,start,end,question in [('11680','2025-01-01','2025-12-31','고농도인 날 얼마나 과소예측했어?'),
        ('11710','2026-01-01','2026-04-30','Timestral PM 단독의 포함률은?'),
        ('11680','2026-05-02','2026-05-02','예측과 실제 오차는?'),('11470','2026-05-01','2026-10-31','관측농도50이상인 날은?')]:
        result=build(region,start,end,question);legacy.append(dict(region=region,start=start,end=end,question=question,seal=result['seal'],result=result))
    save(DIRECTORY/'legacy-baseline.json',legacy)
    print('Registered',len(CASES),'flows',sum(len(c['turns']) for c in CASES),'turns and4legacy results',flush=True)


def independent_numbers(result,source):
    from scripts.research.audit_holdout_journeys import scalar_scores,selected
    from datetime import date,timedelta
    d=result['document'];keys={};maximum=0.
    for row in d['daily']:
        key=(row['horizon'],row['model'],row['region'],row['date']);expected=source[key]
        for field in ('observed','previous','training_p80','predicted','lower','upper'):
            error=abs(float(row[field])-float(expected[field]));maximum=max(maximum,error);assert error<1e-10,field
        assert row['latest_observation_date']==(date.fromisoformat(row['date'])-timedelta(days=row['horizon'])).isoformat()
        assert row['selected']==selected(row,d['focus']);keys.setdefault((row['horizon'],row['model']),[]).append(row)
    for s in d['clock_scores']:
        wanted=scalar_scores([r for r in keys[(s['horizon'],s['model'])] if r['selected']])
        for key,value in wanted.items():
            if value is None:assert s[key] is None
            else:
                error=abs(value-s[key]);maximum=max(maximum,error);assert error<1e-8,key
    return maximum


def run(label):
    from clicomap.assistant.conversation import respond,exports
    from scripts.research.audit_question_flows import resources
    import clicomap.assistant.provider as provider
    provider.request_json=lambda *a,**kw:(_ for _ in ()).throw(AssertionError('No real provider in local contract audit'))
    protocol=json.loads((DIRECTORY/'journey-protocol.json').read_text(encoding='utf-8'));data=resources();flows=[]
    import pandas as pd
    source={(r.horizon,r.model,r.region,str(r.date.date())):r._asdict() for r in pd.read_parquet(DIRECTORY/'paired_forecasts.parquet').itertuples()}
    start_code={p.relative_to(ROOT).as_posix():digest(p) for p in sorted((ROOT/'clicomap').rglob('*.py'))}
    for case in protocol['cases']:
        state=None;turns=[]
        for step in case['turns']:
            rec=dict(text=step['text'],expected=step,errors=[])
            try:
                state=respond(state,step['text'],data,use_llm=False,today='2026-11-05');out=state.get('result');expect=step['expect']
                rec.update(kind=(out or {}).get('kind'),answer=(out or {}).get('summary') or (state.get('clarification') or {}).get('prompt',''),context=state.get('forecast_context'))
                if step['version'] is None:assert out is None,'Expected clarification, not substituted calculation'
                elif step['version']=='pathway':
                    assert out and out['kind']=='pathway'
                    from scripts.research.audit_question_flows import independent_costs
                    from scripts.research.audit_cohort_scope import independent_response
                    independent_costs(out);rec['maximum_effect_error']=independent_response(out['document'])
                else:
                    assert out and out['kind']=='forecast_review','Expected numeric retrospective comparison'
                    doc=out['document'];assert doc['version'].endswith(step['version']),doc['version']
                    for key in ('start','end','region'):
                        if key in expect:assert doc[key]==expect[key],key+' lost'
                    for key in ('reference','subset','operator','threshold','measure','view'):
                        if key in expect:assert doc['focus'][key]==expect[key],key+' lost'
                    if 'horizon' in expect:assert doc['input_clock']['horizon']==expect['horizon'],'Input clock lost'
                    if 'selected_n' in expect:assert next(s['n'] for s in doc['focus_scores'] if s['model']==doc['focus']['reference'] and s.get('horizon',doc.get('input_clock',{}).get('horizon'))==expect['horizon'])==expect['selected_n']
                    bundle=exports(out);assert json.loads(bundle['json'])==out
                    if step['version']=='v3':rec['maximum_numeric_error']=independent_numbers(out,source)
                    from clicomap.planning.documents import fingerprint
                    rec.update(seal=out['seal'],document_summary={k:v for k,v in doc.items() if k not in ('daily','cost')},daily_sha256=fingerprint(doc['daily']))
                if expect.get('restored'):
                    draft=state['fields']['pathway_draft'];assert draft['years']==2
                    assert [draft['annual_budgets'].get(y,draft['annual_budgets'].get(str(y))) for y in (0,1)]==[1000000000,2000000000]
            except Exception as exc:rec['errors'].append(type(exc).__name__+': '+str(exc))
            turns.append(rec)
        flows.append(dict(id=case['id'],turns=turns,passed=not any(t['errors'] for t in turns)))
    assert start_code=={p.relative_to(ROOT).as_posix():digest(p) for p in sorted((ROOT/'clicomap').rglob('*.py'))},'Product changed during audit'
    result=dict(flows=len(flows),passed_flows=sum(f['passed'] for f in flows),turns=sum(len(f['turns']) for f in flows),passed_turns=sum(not t['errors'] for f in flows for t in f['turns']),
        records=flows,product_sha256=start_code,actual_llm_calls=0)
    save(DIRECTORY/('journeys-'+label+'.json'),result)
    print({k:result[k] for k in ('flows','passed_flows','turns','passed_turns')},flush=True)
    for f in flows:
        for t in f['turns']:
            if t['errors']:print(f['id'],t['text'],t['errors'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--register',action='store_true');p.add_argument('--label');a=p.parse_args()
    if a.register:register()
    elif a.label:run(a.label)
    else:p.error('Use --register or --label NAME')
