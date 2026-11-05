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
