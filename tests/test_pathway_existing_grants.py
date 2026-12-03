from copy import deepcopy

import pytest

from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, provider_retry
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_existing_grants import current, recognizes
from clicomap.planning import policy_pathways_v3 as v3, policy_pathways_v4 as v4, policy_pathways_v5 as v5
from clicomap.reporting.calculation_record import build
from funding_support import fund
from pathway_support import request


def _plan():
    baseline=request(24)
    r=v3.promote(baseline)
    city=dict(fund('city',[100_000]*24,policy_id='facility',expiry=[5,18]),name='시비')
    r['funds'].append(city)
    r['budget_krw']=[amount+grant for amount,grant in zip(r['budget_krw'],city['grants_krw'],strict=True)]
    return r


def _turn(state,text,*,today='2026-12-03',**kwargs):
    return respond(state,text,{},today=today,**kwargs)


def _select(_prompt,payload,_schema,**_kwargs):
    return {'input_ids':[row['id'] for row in payload['source_inputs']]}


@pytest.mark.parametrize('question,indices,amount,substitution',[
    ('내년 6월 시비 교부액을 100만원으로 바꿔줘.',[5],1_000_000,'100,000원 → 1,000,000원'),
    ('다음 달 시비 교부금을 1만원 늘려줘.',[0],110_000,'100,000원 + 10,000원 = 110,000원'),
    ('다음 달 시비 교부금 2만원 내려줘.',[0],80_000,'100,000원 − 20,000원 = 80,000원'),
    ('2027년 6월 시비의 교부액에서 3만 원을 줄여줘.',[5],70_000,'100,000원 − 30,000원 = 70,000원'),
    ('2027년 1·3·5월의 시비 교부액은 각각 0원으로 조정해줘.',[0,2,4],0,'100,000원 → 0원'),
    ('내년 1월부터 3월까지 시비 교부액을 매월 30만원으로 잡아줘.',[0,1,2],300_000,'100,000원 → 300,000원'),
])
def test_month_by_account_is_scoped_and_ledger_values_match(question,indices,amount,substitution):
    plan=_plan()
    result=_turn(calculate(new_state(),plan),question)['result']
    doc=result['document']
    r=doc['request']
    expected=plan['funds'][1]['grants_krw'].copy()
    for index in indices:expected[index]=amount
    assert r['funds'][0]==plan['funds'][0]
    assert r['funds'][1]=={**plan['funds'][1],'grants_krw':expected}
    assert r['budget_krw']==[a+b for a,b in zip(r['funds'][0]['grants_krw'],expected,strict=True)]
    values,steps,outputs=build(result)
    assert values[0].label==steps[0].label==outputs[0].label
    assert substitution in steps[0].expression
    assert f'분석 원장 교부액 {amount*len(indices):,}원' in outputs[0].expression
    last=next(row for row in doc['fund_ledger'] if row['fund']=='city' and row['month_index']==indices[-1])
    assert f"월말 잔액 {last['cash_krw']:,.0f}원" in outputs[0].expression


def test_confirm_only_missing_calendar_account_or_value_with_original_quotes(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    plan=_plan()
    initial=calculate(new_state(),plan)
    text='6월 교부액을 줄여줘.'
    holding=_turn(initial,text)
    assert not holding['result'] and '시비' in holding['clarification']['choices']
    holding=_turn(holding,'시비요')
    assert '연도만' in holding['clarification']['prompt']
    holding=_turn(holding,'2027년')
    assert '금액' in holding['clarification']['prompt']
    irrelevant=_turn(holding,'요즘 뭐 먹으면 좋을까?')
    assert irrelevant['fields']==holding['fields']
    state=_turn(irrelevant,'3만원',use_llm=True,config=object())
    assert state['result']['document']['request']['funds'][1]['grants_krw'][5]==70_000
    proof=calculation_source(state)['confirmed_inputs']
    assert [part['value'] for part in proof]==['city','2027-06',30_000]
    assert [part['quote'] for part in proof]==['시비요','2027년','3만원']
    assert all(part['scope_quote']==text for part in proof)


def test_provider_recovery_respects_original_clock_and_applies_increment_once(monkeypatch):
    prior=calculate(new_state(),_plan())
    text='내년 6월 시비 교부액을 20만원 더 늘려줘.'
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *_args,**_kw:{'input_ids':['invalid']})
    held=_turn(prior,text,today='2026-12-31',use_llm=True,config=object())
    assert held['result']==prior['result'] and provider_retry(held)
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    state=_turn(held,PROVIDER_RETRY_ACTION,today='2027-01-01',use_llm=True,config=object())
    grants=state['result']['document']['request']['funds'][1]['grants_krw']
    assert (grants[5],grants[17])==(300_000,100_000)
    assert all(row['quote']==text for row in calculation_source(state)['confirmed_inputs'])


def test_known_relative_year_asks_only_for_month_even_across_midnight(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_select)
    text='내년 시비 교부액을 100만원으로 바꿔줘.'
    held=_turn(calculate(new_state(),_plan()),text,today='2026-12-31')
    assert '2027년을 확인' in held['clarification']['prompt'] and '월만' in held['clarification']['prompt']
    done=_turn(held,'6월로',today='2027-01-01',use_llm=True,config=object())
    assert done['result']['document']['request']['funds'][1]['grants_krw'][5]==1_000_000
    assert calculation_source(done)['confirmed_inputs'][1]['quote']=='6월로'


@pytest.mark.parametrize('text,prompt',[
    ('내년 6월 시비와 구비 교부액을 30만원으로 바꿔줘.','계정이 확인되지'),
    ('내년 6월 시비와 공통 재원 교부액을 30만원으로 바꿔줘.','계정 하나'),
    ('내년 6월 시비 교부액을 30만원만큼 줄여줘.','기준 교부액'),
    ('내년 6월 시비 교부액을 30만원으로 줄여줘.','변경 방향'),
    ('내년 6월 시비 교부액을 약 30만원으로 변경해줘.','금액'),
    ('내년 6월 시비 교부액을 30만~40만원으로 변경해줘.','금액'),
    ('내년 6월 시비 교부액을 30만원으로 바꾸고 매칭 비율도 바꿔줘.','별도 문장'),
    ('내년 6월 시비 교부액을 30만원으로 바꾸고 전체 예산은 유지해줘.','별도 문장'),
    ('내년 6월 13일 시비 교부액을 30만원으로 바꿔줘.','월별 교부액'),
    ('내년 6월 시비 교부액을 30만원으로 바꿔줘; 내년 6월 시비 교부액을 40만원으로 바꿔줘.','두 번'),
])
def test_conflicting_or_underspecified_grants_never_change_plan(text,prompt):
    origin=calculate(new_state(),_plan())
    pending=_turn(origin,text)
    assert pending['result'] is None and prompt in pending['clarification']['prompt']
    assert pending['fields']['pathway_request']==origin['fields']['pathway_request']
    assert _turn(pending,'변경 취소')['result']==origin['result']


def test_grant_readback_does_not_qualify_as_an_edit():
    assert not recognizes('2027년 6월 시비 교부액이 100만원 맞아요?',_plan())
    assert not recognizes('다음 달 구비 대신 공통 계정에서 지급해줘.',_plan())


def test_unrecognized_named_account_cannot_default_to_the_one_available_fund():
    plan=v3.promote(request())
    state=_turn(calculate(new_state(),plan),'내년 6월 환경특별회계 교부액을 100만원으로 바꿔줘.')
    assert not state['result'] and '계정이 확인되지' in state['clarification']['prompt']
    assert state['fields']['pathway_request']==plan


def test_frozen_period_is_guarded_and_existing_response_and_funding_contracts_are_preserved():
    plan=v4.promote(_plan())
    plan['financing']['matching']=[dict(policies=['facility'],components=['capex'],from_month=0,through_month=23,
        timing='monthly',scope='per_policy',cost_basis='each_component',shares={'city':.5,'shared':.5},basis='합성 매칭')]
    plan['frozen_months']=1
    plan['policies'][0]['orders'][0]=0
    for acct in plan['funds']:acct['fixed_payments_krw'][0]=0
    plan['financing']['fixed_allocations']=[dict(fund=acct['id'],policy='facility',month=0,component=comp,payment_krw=0,basis='합성 확정 지급')
        for acct in plan['funds'] for comp in ('capex','variable_opex','fixed_opex')]
    plan=v5.wrap(plan,[dict(policy='facility',from_month=1,lag_months=1,ramp_months=0.,basis='합성 효과 지연')])
    with pytest.raises(ValueError,match='확정된 과거'):
        edit_request(plan,'2027년 1월 시비 교부액을 20만원으로 바꿔줘.')
    state=_turn(calculate(new_state(),plan),'2027년 6월 시비 교부액을 20만원으로 바꿔줘.')
    r=state['result']['document']['request']
    assert r['schema']==5 and r['cohort_response']==plan['cohort_response']
    assert r['financing']==plan['financing']
    assert r['funds'][1]['fixed_payments_krw']==plan['funds'][1]['fixed_payments_krw']
    assert r['funds'][1]['grants_krw'][:6]==[100_000]*5+[200_000]


def test_saved_source_funding_and_expiry_are_reconciled_with_grant_change():
    from test_pathway_source_funds import source_draft

    base=request(4,start='2026-10',budget_krw=[100_000,0,0,0])
    state=new_state()
    state['fields']['pathway_draft']=source_draft()
    original=calculate(state,base)
    old=deepcopy(original['fields']['pathway_request'])
    changed=_turn(original,'이번 달 국비 교부액을 3만원으로 수정해줘.')
    assert not changed['clarification']
    doc=changed['result']['document']
    r=doc['request']
    assert r['funds'][1]==old['funds'][1]
    assert r['funds'][0]['expiry_months']==[2]
    assert r['funds'][0]['grants_krw']==[60_000,0,30_000,0]
    snapshot=r['provenance']['conversation_source_funding']
    assert snapshot['grants']['national']=={'2026-10':60_000,'2026-12':30_000}
    assert snapshot['amounts_krw']['national']==90_000
    assert current(r)
    assert '불용' in build(changed['result'])[2][0].expression


def test_applied_grant_is_distinct_from_branch_adjusted_grant():
    plan=_plan()
    plan['rules']=[dict(fund='city',at_month=0,from_month=1,indicator='uptake',operator='lt',threshold=50.,budget_multiplier=.5)]
    plan['observations']=[dict(month=0,indicator='uptake',value=40.,basis='scenario',source='합성 참여율')]
    state=_turn(calculate(new_state(),plan),'내년 6월 시비 교부액을 100만원으로 바꿔줘.')
    values,steps,outputs=build(state['result'])
    assert '설정한 교부액 1,000,000원' in values[0].expression
    assert '분석 원장 교부액 500,000원' in outputs[0].expression
    assert '조건부 재원 규칙 반영' in outputs[0].expression
    assert '+ 500,000원' in steps[0].expression
