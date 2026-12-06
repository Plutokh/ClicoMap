"""Provider output cannot invent support scope, eligibility, or amount roles."""
import pytest
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.capacity_intake import REFERENCE,DESIGN_UNIT
from clicomap.assistant import provider
from fiscal_support import resources


@pytest.mark.parametrize('question,updates,expected',[
    ('서울 강남구 보일러 대당 지원금50만원으로 설계하면1억원으로 몇 가구 지원하나요?',
     [dict(key='unit_support_krw',value=600000,quote='50만원'),dict(key='budget_million',value=.5,quote='50만원')],200),
    ('서울 강남구 보일러 신청40가구인데 예산5천만원으로 몇 가구 지원할 수 있나요?',
     [dict(key='boiler_capacity',value=40,quote='신청40가구'),dict(key='boiler_applicants',value=100,quote='신청40가구')],83),
    ('서울 강남구 보일러 지원에 예산5천만원이면 몇 가구 가능한가요?',
     [dict(key='quantity_basis',value='design_confirmed',quote='몇 가구'),dict(key='quantity_scope',value='financial_only_confirmed',quote='몇 가구')],83),
])
def test_untrusted_ai_proposals_cannot_release_design_confirmation_or_change_amount_roles(monkeypatch,question,updates,expected):
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs:dict(route='comparison',updates=updates))
    r=resources();s=respond(new_state(),question,r,use_llm=True,config=object(),today='2026-10-29')
    assert not s['result'] and s['fields'].get('quantity_basis') is None
    assert s['route']=='portfolio' and s['fields']['budget_million']==(100 if expected==200 else 50)
    assert s['fields'].get('boiler_capacity') is None
    choice=next(c for c in s['clarification']['choices'] if c in (REFERENCE,DESIGN_UNIT))
    s=respond(s,choice,r,today='2026-10-29');assert s['result']['document']['conditional_quantity_upper']==expected


def test_known_unit_reply_skips_the_provider_instead_of_waiting_for_ai(monkeypatch):
    r=resources();s=respond(new_state(),'서울 강남구 보일러 대당60만원이 맞는지 모르겠어요. 예산5천만원으로 몇 가구 지원하나요?',r,today='2026-10-29')
    assert s['pending_recheck']['keys']==['unit_support_krw']
    def forbidden(*args,**kwargs):raise AssertionError('A known unit-price reply must not invoke the provider')
    monkeypatch.setattr(provider,'request_json',forbidden)
    s=respond(s,'50만원',r,use_llm=True,config=object(),today='2026-10-29')
    assert s['fields']['unit_support_krw']==500000 and not s['result']


def test_spoken_support_plan_unit_price_and_paid_count_are_distinct(monkeypatch):
    from clicomap.assistant.capacity_intake import edit_amount_candidates
    from clicomap.assistant.conversation import validate_result
    from clicomap.assistant.interpretation import create,validate

    r = resources()
    r['regions'].append({'code':'42720','name':'강원특별자치도 홍천군'})
    question = ('2025년 홍천군에서 가정용 저녹스 보일러를 10대 지원할 계획이에요. '
                '예산 600만원에 대당 지원금 60만원으로 최대 몇 대 가능한가요?')
    opening = respond(None,question,r,today='2026-12-06')
    assert opening['fields']['boiler_quantity'] == 10
    assert 'boiler_capacity' not in opening['fields']
    candidates = edit_amount_candidates(question,opening['fields'],{})
    assert {row['key']:row['value'] for row in candidates} == {
        'boiler_quantity':10,'unit_support_krw':600_000,'budget_million':6}
    first = respond(opening,DESIGN_UNIT,r,today='2026-12-06')
    revised = respond(first,'대당 지원금만 50만원으로 바꾸면?',r,today='2026-12-06')
    record = validate_result(revised['result'])['document']
    assert record['requested_plan']['quantity'] == 10 and record['conditional_quantity_upper'] == 12
    assert record['request']['budget_krw'] == 6_000_000 and record['request']['unit_support_krw'] == 500_000
    config = provider.Connection('https://provider.invalid','test','test')
    def choose(_instructions,payload,_schema,**_kwargs):
        source, = payload['source_inputs']
        assert source['key'] == 'boiler_quantity'
        return {'input_ids':[source['id']]}

    monkeypatch.setattr(provider,'request_json',choose)
    plan = respond(revised,'총 지원 계획은 11대예요.',r,today='2026-12-06',use_llm=True,config=config)
    assert plan['result']['document']['requested_plan']['quantity'] == 11
    assert plan['result']['document']['conditional_quantity_upper'] == 12
    assert plan['extraction']['ai_updates'] == {'boiler_quantity':11}
    validate(create(plan['result'],plan['extraction']),plan['result'])
    actual = respond(plan,'실제로는 몇 대에 지급됐어?',r,today='2026-12-06')
    assert actual['extraction']['read_only'] and actual['result'] == plan['result']
    assert '지급 실적을 확인하려면' in actual['messages'][-1]['content']


def test_spoken_plan_keeps_a_separately_declared_eligible_cap():
    from clicomap.assistant.conversation_parse import local

    r = resources()
    q = ('서울 강남구 보일러를 10대 보급할 예정인데 적격 상한은 8대예요. '
         '예산 600만원과 대당 지원금 60만원으로 몇 가구 지원할 수 있나요?')
    route, fields, issues = local(q,r['regions'],today='2026-12-06')
    assert route == 'portfolio' and not issues
    assert fields['boiler_quantity'] == 10 and fields['boiler_capacity'] == 8
    assert fields['budget_million'] == 6 and fields['unit_support_krw'] == 600_000
    capped = q.replace('10대 보급할 예정인데 적격 상한은 8대예요','최대 8대 보급할 예정이에요')
    _, fields, _ = local(capped,r['regions'],today='2026-12-06')
    assert 'boiler_quantity' not in fields and fields['boiler_capacity'] == 8
