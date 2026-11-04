"""Verify frozen finance conversations, native engine identity and arithmetic."""
from hashlib import sha256
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.audit_financing_intake import DIRECTORY,code,digest,independent_finance,write


def summary(label='release'):
    read=lambda name:json.loads((DIRECTORY/name).read_text(encoding='utf-8'))
    p=read('protocol.json');final=read(label+'.json');first=read('first.json')
    assert final['protocol_sha256']==digest(DIRECTORY/'protocol.json')
    assert final['producer_sha256']==digest(ROOT/'scripts/research/audit_financing_intake.py')
    assert final['code_sha256']==code(),'Current code differs from the final conversation replay'
    assert final['passed_flows']==final['flows']==8 and final['passed_turns']==final['turns']==54
    from clicomap.planning.pathway_service import validate
    from scripts.research.audit_question_flows import independent_costs
    from scripts.research.audit_cohort_scope import independent_response
    finance_error=0.;effect_error=0.
    for case,expected in zip(final['cases'],p['cases'],strict=True):
        assert [t['expected'] for t in case['turns']]==expected['turns']
        for t in case['turns']:
            assert not t['errors']
            if 'document' not in t:continue
            d=t['document'];validate(d);independent_costs(dict(kind='pathway',document=d))
            effect_error=max(effect_error,independent_response(d));finance_error=max(finance_error,independent_finance(d))
    engines=['policy_pathways','policy_pathways_v2','policy_pathways_v3','policy_pathways_v4','policy_pathways_v5',
             'financing_contracts','financing_constraints','funding_accounts']
    unchanged={}
    for name in engines:
        path='clicomap/planning/'+name+'.py'
        original=subprocess.check_output(['git','show','3e2a95c:'+path],cwd=ROOT)
        assert sha256(original).hexdigest()==digest(ROOT/path),'Native finance/response mathematics changed'
        unchanged[path]=digest(ROOT/path)
    m01=next(c for c in final['cases'] if c['id']=='M01')
    diagnostic=next(t['document'] for t in m01['turns'] if t.get('document',{}).get('status')=='diagnostic_no_feasible_plan')
    assert diagnostic['nominal_spend_krw']==499800000 and diagnostic['minimum_spend_ledger'][0]['shortfall_krw']==200000
    return dict(version='financing_intake_verified_v1',flows=8,turns=54,numeric_results=final['numeric_results'],
      first_passed_flows=first['passed_flows'],first_passed_turns=first['passed_turns'],
      first_failures=[dict(flow=c['id'],text=t['text'],errors=t['errors']) for c in first['cases'] for t in c['turns'] if t['errors']],
      maximum_finance_residual_krw=finance_error,maximum_effect_roundoff_kg=effect_error,
      example=dict(budget_krw=500000000,payment_krw=499800000,minimum_shortfall_krw=200000,status=diagnostic['status']),
      unchanged_native_engines=unchanged,actual_llm_api_calls=0,trained_or_promoted=False,
      files={name:digest(DIRECTORY/name) for name in ('protocol.json','scope.json','before-source-intake.py','first.json',label+'.json')})


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=('build','check'));parser.add_argument('--label',default='release');a=parser.parse_args();result=summary(a.label);name='summary.json' if a.label=='final' else a.label+'-summary.json'
    if a.mode=='build':write(DIRECTORY/name,result)
    else:
        expected=json.loads((DIRECTORY/name).read_text(encoding='utf-8'));assert result==expected
        manifest=json.loads((DIRECTORY/'artifacts.json').read_text(encoding='utf-8'));assert all(digest(DIRECTORY/name)==value for name,value in manifest.items())
    print('Finance question/native engine/source/arithmetic checks PASS',flush=True)
