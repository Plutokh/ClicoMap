from copy import deepcopy
import json

import pytest

from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_intake import merge
from clicomap.assistant.pathway_source_funds import apply
from clicomap.assistant.pathway_edits import edit_request
from scripts.research.audit_source_composition import initial,CARRY,EXPIRE,MINIMUM


def ready(kind='matching',expired=True):
    req,draft=initial(kind,expired=expired);s=new_state();s['fields']['pathway_draft']=draft
    return calculate(s,req)


def ask(s,text):return respond(s,text,dict(regions=[]),today='2026-11-05',use_llm=False)


@pytest.mark.parametrize('kind',['matching','independent','vintage'])
def test_carry_survives_minimum_upgrade_without_mutating_history_or_rewriting_original_inputs(kind):
    old=ready(kind);frozen=deepcopy(old)
    carry=ask(old,CARRY);assert carry['result']
    later=ask(carry,MINIMUM);out=later['result'];assert out
    d=out['document'];r=d['request'];source=later['fields']['pathway_draft']['source_funding']
    assert old==frozen and r['provenance']['conversation_source_funding_initial']['expiry']['national']=='2026-10'
    assert all(not f['expiry_months'] for f in r['funds']) and source['expiry']['national'] is None
    assert source==r['provenance']['conversation_source_funding']
    assert sum(sum(v) for v in d['orders'].values())==2 and d['status']=='conditional_plan'
    assert d['nominal_spend_krw']==100000 and d['minimum_spend_ledger'][0]['shortfall_krw']==0
    assert json.loads(exports(out)['json'])==out
    replay=calculate(later,later['fields']['pathway_request'])
    assert replay['fields']['pathway_request']==later['fields']['pathway_request']
    if kind=='vintage':
        assert r['schema']==5 and r['base_schema']==4 and r['cohort_response']==frozen['fields']['pathway_request']['cohort_response']
        assert r['policies'][0]['existing']==frozen['fields']['pathway_request']['policies'][0]['existing']


def test_multiple_expiry_dates_survive_and_one_source_can_be_explicitly_changed_again():
    s=ask(ready(expired=False),EXPIRE)
    s=ask(s,MINIMUM);assert s['result']['document']['status']=='diagnostic_no_feasible_plan'
    state=s['fields']['pathway_draft']['source_funding']
    assert state['expiry_calendar']=={'national':['2026-10','2026-11'],'district':['2026-10','2026-11']}
    assert s['result']['document']['minimum_spend_ledger'][0]['shortfall_krw']==100000
    s=ask(s,'국비는전체 기간 이월 가능');assert s['result']
    r=s['result']['document']['request'];funds={f['id']:f for f in r['funds']}
    assert funds['source_national']['expiry_months']==[] and funds['source_district']['expiry_months']==[0,1]
    assert s['result']['document']['nominal_spend_krw']==100000


def test_two_simultaneous_different_expiry_changes_require_confirmation():
    s=ready();r=s['fields']['pathway_request'];draft=s['fields']['pathway_draft']
    edited,_=edit_request(r,CARRY)
    incoming=merge(draft,'국비는2026년11월 잔액 소멸');before=deepcopy((edited,incoming))
    with pytest.raises(ValueError,match='충돌'):apply(edited,incoming)
    assert (edited,incoming)==before


def test_stale_draft_with_new_minimum_inherits_the_explicit_plan_carry_edit():
    s=ready();r=s['fields']['pathway_request'];draft=s['fields']['pathway_draft']
    edited,_=edit_request(r,CARRY)
    updated=apply(edited,merge(draft,MINIMUM))
    assert all(not f['expiry_months'] for f in updated['funds'])
    assert updated['financing']['minimum_spend'][0]['minimum_krw']==100000


def test_later_grant_is_reconciled_but_cannot_cover_a_missing_matching_share():
    s=ready(expired=False);r=deepcopy(s['fields']['pathway_request'])
    r['funds'][1]['grants_krw'][1]+=10000;r['budget_krw'][1]+=10000
    s=calculate(s,r)
    state=s['fields']['pathway_draft']['source_funding']
    assert state['grants']['district']=={'2026-11':50000} and state['amounts_krw']['district']==50000
    assert state['amount_basis']['district']=='confirmed_plan_account'
    s=ask(s,'전체 재원은2026년10월부터2026년11월까지 최소11만원 집행')
    assert s['result']['document']['status']=='diagnostic_no_feasible_plan'
    assert s['result']['document']['nominal_spend_krw']==100000
    assert s['result']['document']['minimum_spend_ledger'][0]['shortfall_krw']==10000


def frozen(s):
    r=deepcopy(s['fields']['pathway_request']);d=s['result']['document'];r['frozen_months']=1
    r['policies'][0]['orders'][0]=d['orders']['facility'][0]
    for f in r['funds']:f['fixed_payments_krw'][0]=next(x['payment_krw'] for x in d['fund_ledger'] if x['fund']==f['id'] and x['month_index']==0)
    r['financing']['fixed_allocations']=[deepcopy(x) for x in d['allocation_ledger'] if x['month']==0]
    return r


def test_future_grant_edit_keeps_confirmed_component_payments_and_previous_grants_cannot_be_rebased():
    s=ready(expired=False);r=frozen(s);allocations=deepcopy(r['financing']['fixed_allocations'])
    r['funds'][1]['grants_krw'][1]+=10000;r['budget_krw'][1]+=10000
    checked=apply(r,s['fields']['pathway_draft'])
    assert checked['financing']['fixed_allocations']==allocations
    assert checked['funds'][0]['fixed_payments_krw'][0]==0
    bad=deepcopy(r);bad['funds'][0]['grants_krw'][0]+=10000;bad['budget_krw'][0]+=10000
    with pytest.raises(ValueError,match='확정된 과거'):apply(bad,s['fields']['pathway_draft'])


def test_added_unrepresented_account_is_not_dropped():
    s=ready('independent');r=deepcopy(s['fields']['pathway_request'])
    extra=deepcopy(r['funds'][0]);extra.update(id='additional',grants_krw=[0,0]);r['funds'].append(extra)
    with pytest.raises(ValueError,match='계정의 추가·삭제'):apply(r,s['fields']['pathway_draft'])


@pytest.mark.parametrize('expired,change',[(True,CARRY),(False,EXPIRE)])
def test_payment_obligation_and_calendar_edits_have_the_same_numerical_result_in_either_order(expired,change):
    a=ask(ask(ready(expired=expired),change),MINIMUM)['result']['document']
    b=ask(ask(ready(expired=expired),MINIMUM),change)['result']['document']
    assert a['orders']==b['orders'] and a['fund_ledger']==b['fund_ledger']
    assert a['matching_ledger']==b['matching_ledger'] and a['minimum_spend_ledger']==b['minimum_spend_ledger']
