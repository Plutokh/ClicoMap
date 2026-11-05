"""Mocked provider contract checks; this is not live LLM accuracy evidence."""
from clicomap.assistant import provider
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.conversation_parse import llm_patch
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.assistant.interpretation import create as lineage
from fiscal_support import resources,selected


def test_ai_cannot_turn_a_policy_earmark_into_an_aggregate_or_release_its_limit(monkeypatch):
    q='서울 강남구에서3년간 차량 지원예산3천만원과 보일러 지원예산2천만원을 각각 지켜서 NOx를 최대한 줄여줘.'
    proposals=[dict(key='budget_million',value=30,quote='차량 지원예산3천만원'),dict(key='fund_transfer',value='allowed',quote='각각 지켜서'),
        dict(key='vehicle_fund_krw',value=50_000_000,quote='차량 지원예산3천만원'),dict(key='portfolio_basis',value='references_confirmed',quote='NOx를 최대한 줄여줘')]
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=proposals))
    r=resources();s=respond(new_state(),q,r,use_llm=True,config=object(),today='2026-10-29')
    assert 'budget_million' not in s['fields'] and s['fields']['vehicle_fund_krw']==30_000_000
    assert s['fields']['fund_transfer']=='forbidden' and not s['result']
    assert all(p['status']=='ignored' for p in s['extraction']['proposals'])
    s=respond(s,CONFIRM,r,today='2026-10-29');assert s['result'],s['clarification']
    assert selected(s['result']['document'])['quantities']==[1,33]
    trace=lineage(s['result'],s['extraction']);assert any(row['항목']=='차량 예산 한도' for row in trace['rows'])


def test_ai_cannot_broaden_a_boiler_question_to_both_technologies(monkeypatch):
    q='서울 강남구에서3년간 예산5천만원으로 LNG 보일러 지원을 해서 NOx를 가장 많이 줄여줘.'
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=[dict(key='execution_focus',value='both',quote='LNG 보일러 지원')]))
    r=resources();s=respond(new_state(),q,r,use_llm=True,config=object(),today='2026-10-29')
    assert s['fields']['execution_focus']=='boiler'
    s=respond(s,CONFIRM,r,today='2026-10-29');assert selected(s['result']['document'])['quantities']==[0,83]


def test_ai_cannot_remove_a_source_or_cashflow_pending_condition(monkeypatch):
    q='서울 강남구에서3년간 예산5천만원, 국비3천만원과 구비2천만원으로 NOx를 줄여줘. 연말까지 집행해야 해.'
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=[dict(key='funding_pending',value='',quote='연말까지 집행해야 해')]))
    r=resources();s=respond(new_state(),q,r,use_llm=True,config=object(),today='2026-10-29')
    draft=s['fields']['pathway_draft']
    assert draft['source_funding']['amounts_krw']=={'national':30_000_000,'district':20_000_000}
    assert {'source_funding:mode','source_funding:spending'}<=draft['literal_issues'].keys() and not s['result']
    s=respond(s,CONFIRM,r,today='2026-10-29');assert not s['result']


def test_direct_patch_rejects_no_literal_consent_and_uses_local_budget_roles(monkeypatch):
    q='차량 전용 예산3천만원과 보일러 전용 예산2천만원. 서로 전용할 수 없어.'
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=[dict(key='budget_million',value=50,quote=q)]))
    _,values=llm_patch(q,{},resources()['regions'],object())
    assert values=={}
