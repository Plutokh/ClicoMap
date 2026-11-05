"""Replay the frozen earlier finance questions, without writing to that study."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.audit_source_composition import DIRECTORY,digest,write,code


def main(label='compatibility'):
    from clicomap.assistant.conversation import respond,exports
    from clicomap.assistant.conversation_models import validate_result
    from scripts.research.audit_question_flows import resources
    import clicomap.assistant.provider as provider
    def forbidden(*a,**k):raise AssertionError('No real LLM calls')
    provider.request_json=forbidden
    source=ROOT/'data/financing_intake/2026-11-05';protocol=source/'protocol.json';baseline=source/'release.json'
    p=json.loads(protocol.read_text(encoding='utf-8'));old=json.loads(baseline.read_text(encoding='utf-8'));before=code();data=resources();flows=[]
    for case,previous in zip(p['cases'],old['cases'],strict=True):
        assert case['id']==previous['id'];state=None;rows=[]
        for step,wanted in zip(case['turns'],previous['turns'],strict=True):
            errors=[]
            try:
                state=respond(state,step['text'],data,today='2026-11-05',use_llm=False);out=state.get('result')
                assert bool(out)==step['result'],'Result/confirmation differs'
                if out:
                    validate_result(out);assert json.loads(exports(out)['json'])==out
                    assert out['document']==wanted['document'],'Earlier full numerical ledger differs'
                    assert out['seal']==wanted['result_seal'],'Earlier result display/conditions differ'
            except Exception as error:errors.append(type(error).__name__+': '+str(error))
            rows.append(dict(text=step['text'],errors=errors,result_seal=(state.get('result') or {}).get('seal')))
        flows.append(dict(id=case['id'],passed=not any(x['errors'] for x in rows),turns=rows));print(case['id'],'PASS' if flows[-1]['passed'] else 'FAIL',flush=True)
    assert code()==before,'Product changed during replay'
    result=dict(version='finance_composition_compatibility_v1',sources={str(path.relative_to(ROOT)):digest(path) for path in (protocol,baseline)},
      code_sha256=before,cases=flows,flows=len(flows),passed_flows=sum(f['passed'] for f in flows),turns=sum(len(f['turns']) for f in flows),
      passed_turns=sum(not t['errors'] for f in flows for t in f['turns']),scope='Exact full ledgers and result seals for earlier unchanged finance journeys. Not LLM or field-effect validation. Earlier frozen artifacts are read only.')
    write(DIRECTORY/(label+'.json'),result);print({k:result[k] for k in ('flows','passed_flows','turns','passed_turns')},flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--label',default='compatibility');main(parser.parse_args().label)
