from copy import deepcopy
import pytest
from pathway_support import request,policy
from clicomap.planning.pathway_comparison import requests
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.conversation import new_state
from clicomap.assistant.conversation_models import validate_result
from clicomap.planning.documents import fingerprint
from clicomap.reporting.policy_pathways import exports

def test_staged_and_front_funding_are_distinct_fully_recorded_budget_scenarios():
    r=request(36,budget_krw=[30000 if t==0 else 60000 if t==12 else 100000 if t==24 else 0 for t in range(36)])
    alternatives=requests(r,['flat_budget','front_budget'])
    assert all(sum(a['request']['budget_krw'])==sum(r['budget_krw']) for a in alternatives)
    assert alternatives[1]['request']['budget_krw']==[190000]+[0]*35
    r['comparisons']=['flat_budget','front_budget'];s=calculate(new_state(),r)
    result=s['result'];assert validate_result(result)==result
    assert len(result['comparison_documents'])==2 and len(result['tables']['실행 경로·민감도 비교'])==3
    assert result['tables']['실행 경로·민감도 비교'][0]['상태']=='입력 조건 충족'
    assert '첫달 전액' in exports(result)['html'] and result['document']['request']['budget_krw'][12]==60000
    changed=deepcopy(result);changed['comparison_documents'][0]['basis']='원래 예산에서 실행 가능한 안'
    changed.pop('seal');changed['seal']=fingerprint(changed)
    with pytest.raises(ValueError):validate_result(changed)

def test_zero_lag_sensitivity_preserves_cost_scope_and_does_not_mutate_original():
    p=policy(12,orders=[1]+[0]*11,lag_months=6,opex_krw=[0]*12)
    r=request(12,mode='evaluate',policies=[p]);r['comparisons']=['zero_lag'];before=deepcopy(r)
    result=calculate(new_state(),r)['result'];other=result['comparison_documents'][0]['document']
    assert r==before and result['document']['request']['policies'][0]['lag_months']==6
    assert other['totals']['NOx']['low_kg']>result['document']['totals']['NOx']['low_kg']
    assert other['nominal_spend_krw']==result['document']['nominal_spend_krw']

def test_observed_history_is_frozen_and_never_treated_as_policy_effect():
    from municipal_support import context
    r=request(12);observed=context();s=calculate(new_state(),r,observed);result=s['result']
    assert result['observation_context']==observed and observed['policy_effect'] is False
    assert '지역의 과거 관측' in exports(result)['html']
    altered=deepcopy(result);altered['observation_context']['region']='31140'
    altered.pop('seal');altered['seal']=fingerprint(altered)
    with pytest.raises(ValueError):validate_result(altered)

def test_funding_sensitivity_cannot_rewrite_frozen_history_or_conditional_funding():
    r=request(frozen_months=1);r['policies'][0]['orders'][0]=0
    with pytest.raises(ValueError,match='확정 과거'):requests(r,['front_budget'])
