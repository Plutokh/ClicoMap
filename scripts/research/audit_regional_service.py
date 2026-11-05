"""Registered conversation execution; no model fitting or real LLM calls."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DIRECTORY = ROOT / 'data/regional_forecast_service/2026-11-05'


def digest(path): return sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False); f.write('\n')


def register():
    from scripts.research.regional_service_cases import cases
    flows = cases()
    save(DIRECTORY / 'journey-protocol.json', dict(registered_at=datetime.now(timezone.utc).isoformat(),
        flows=flows, flow_count=len(flows), turns=sum(len(x['turns']) for x in flows),
        source='Registered six-region study; same original observations/predictions, no new fit/default promotion',
        actual_llm_calls=0, corpus_sha256=digest(ROOT / 'scripts/research/regional_service_cases.py'), producer_sha256=digest(__file__)))
    print('Registered', len(flows), 'flows', sum(len(x['turns']) for x in flows), 'turns', flush=True)


def expectation(state, expected):
    out = state.get('result'); context = state.get('forecast_context', {}); errors = []
    if expected.get('no_result') and out: errors.append('Must clarify, not compute')
    if 'pending' in expected and expected['pending'] not in context.get('review_issues', {}): errors.append('Missing pending '+expected['pending'])
    if 'version' in expected:
        if not out: return errors+['Expected a computed result']
        d=out.get('document', {}); focus=d.get('focus', {}); decision=d.get('decision', {})
        values=dict(version=d.get('version'), region=d.get('region'), horizon=d.get('input_clock', {}).get('horizon'),
            reference=focus.get('reference'), subset=focus.get('subset'), view=focus.get('view'),
            display=d.get('display_intent'), decision_view=decision.get('view'), rule=decision.get('rule'),
            event_threshold=decision.get('threshold'), event_operator=decision.get('operator'),
            start=d.get('start'), end=d.get('end'), pairs=d.get('pairs'),
            focus_n=next((x['n'] for x in d.get('focus_scores',[]) if x['model']==focus.get('reference')), None))
        for key,value in expected.items():
            if key in values and values[key]!=value: errors.append(key+': '+str(values[key])+' != '+str(value))
    return errors


def run(label):
    from scripts.research.audit_question_flows import resources
    from clicomap.assistant.conversation import respond, exports
    import clicomap.assistant.provider as provider
    provider.request_json=lambda *a,**k: (_ for _ in ()).throw(AssertionError('Real LLM forbidden'))
    protocol=json.loads((DIRECTORY/'journey-protocol.json').read_text(encoding='utf-8'))
    data=resources(); records=[]; passed=0
    for case in protocol['flows']:
        state=None; turns=[]
        for item in case['turns']:
            errors=[]
            try:
                state=respond(state,item['text'],data,today='2026-11-05')
                errors=expectation(state,item['expected'])
                out=state.get('result')
                if out and out.get('document',{}).get('version')=='question_forecast_review_v4':
                    exports(out)
                    # The independent source audit is added by a separate verifier.
            except Exception as exc: errors.append(type(exc).__name__+': '+str(exc))
            passed+=not errors
            out=(state or {}).get('result');d=(out or {}).get('document',{})
            turns.append(dict(text=item['text'],errors=errors,answer=(state or {}).get('messages',[{}])[-1].get('content',''),
                pending=(state or {}).get('forecast_context',{}).get('review_issues',{}),
                result=None if not out else dict(version=d.get('version'),region=d.get('region'),start=d.get('start'),end=d.get('end'),
                    input_clock=d.get('input_clock'),focus=d.get('focus'),decision=d.get('decision'),metrics=out.get('metrics'),
                    document_sha256=sha256(json.dumps(d,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest())))
        records.append(dict(id=case['id'],turns=turns))
    save(DIRECTORY/(label+'.json'),dict(protocol_sha256=digest(DIRECTORY/'journey-protocol.json'),records=records,
        flows=len(records),passed_flows=sum(all(not t['errors'] for t in r['turns']) for r in records),
        turns=sum(len(r['turns']) for r in records),passed_turns=passed,actual_llm_calls=0,
        product_sha256={p.relative_to(ROOT).as_posix():digest(p) for p in (ROOT/'clicomap').rglob('*.py')},producer_sha256=digest(__file__)))
    print(label,passed,'/',sum(len(r['turns']) for r in records),'turns',flush=True)
    print([(r['id'],t['text'],t['errors']) for r in records for t in r['turns'] if t['errors']][:15],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--register',action='store_true');p.add_argument('--label')
    args=p.parse_args()
    if args.register:register()
    elif args.label:run(args.label)
    else:p.error('Choose register or a new label')
