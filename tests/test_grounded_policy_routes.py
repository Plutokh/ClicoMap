"""Reproduce provider route suggestions seen during the frozen-question audit."""
import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.portfolio_parse import CONFIRM
from portfolio_support import resources


REGIONS = [
    dict(code='41190',name='경기도 부천시'), dict(code='44210',name='충청남도 서산시'),
    dict(code='44800',name='충청남도 홍성군'), dict(code='47190',name='경상북도 구미시'),
    dict(code='29200',name='광주광역시 광산구'),
]


def ask(text, state=None, *, live=True):
    catalogue = resources()
    catalogue['regions'] = [*catalogue['regions'], *REGIONS]
    return respond(state or new_state(),text,catalogue,use_llm=live,config=object(),today='2026-11-12')


def stub(monkeypatch, route, *updates):
    proposals = [dict(key=key,value=value,quote=quote) for key,value,quote in updates]
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route=route,updates=proposals))


@pytest.mark.parametrize(('route','text','topic'),[
    ('portfolio','부천시에서 대기배출 5종 사업장 30곳 중 오래된 10곳부터 방지시설 보조금을 주고 싶어요.','사업장·산업공정'),
    ('portfolio','광주 광산구에서 어린이집 주변 공사장과 산업단지 중 주민이 실제로 느낄 효과가 큰 곳에 돈을 쓰고 싶어요.','공사장·도로 먼지'),
    ('comparison','구미시 도금 공장에서 기존 집진시설 수리와 통째로 교체 중 5년 운영비까지 보면 뭐가 유리해요?','사업장·산업공정'),
])
def test_a_guessed_calculation_route_cannot_replace_the_named_policy(monkeypatch, route, text, topic):
    stub(monkeypatch,route)
    state = ask(text)
    assert state['route'] not in ('portfolio','comparison')
    assert state['result'] is None
    assert topic in state['messages'][-1]['content']
    assert any(p['key']=='route' and p['value']==route and p['status']=='ignored' for p in state['extraction']['proposals'])


def test_sector_and_region_survive_a_model_suggestion_on_followup(monkeypatch):
    state = ask('홍성군 돼지 농가 30곳에 분뇨 덮개를 씌우면 암모니아가 몇 톤 줄어요?',live=False)
    stub(monkeypatch,'portfolio')
    followup = ask('돼지 마릿수가 아니라 농가별 저장조 용량으로 계산할 수 있어요?',state)
    assert followup['route'] == 'specialist'
    assert followup['fields']['region'] == '44800'
    assert followup['fields']['specialist_kind'] == 'farm'
    assert '평균 충전율' in followup['messages'][-1]['content']
    assert '보일러' not in followup['messages'][-1]['content']
    assert followup['result'] is None


def test_bounding_a_route_does_not_discard_grounded_conditions(monkeypatch):
    stub(monkeypatch,'portfolio',('region','서산시','충남 서산시'))
    state = ask('충남 서산시에서 도장 공장 8곳에 산화장치를 달면 어떤 물질이 줄고 가스 사용은 얼마나 늘까요?')
    assert state['fields']['region'] == '44210'
    assert state['extraction']['ai_updates'] == {'region':'44210'}
    assert 'NOx·CO' in state['messages'][-1]['content']
    assert '가스 계량값' in state['clarification']['prompt']


def test_real_minimum_cost_flow_can_use_the_supported_portfolio(monkeypatch):
    stub(monkeypatch,'portfolio',('portfolio_goal','NOx','NOx'))
    state = ask('서울 강남구에서 3년 동안 NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘')
    assert state['route'] == 'portfolio'
    assert state['fields']['nox_minimum_tonnes'] == .1
    assert state['clarification']['choices']
    done = ask(CONFIRM,state,live=False)
    assert done['result']['kind'] == 'requirements'
    assert done['result']['document']['request']['minimum_tonnes'] == {'NOx':.1}
    assert done['result']['document']['request']['budget_krw'] is None


def test_school_area_minimum_share_blocks_unconstrained_ranking(monkeypatch):
    stub(monkeypatch,'portfolio')
    state = ask('광주 광산구입니다. 공장 배출 사업비 중 일부를 취약지역에 따로 배정할 수 있습니다. 전체 감축을 유지하면서 학교 주변에 예산 최소 30%를 보장하는 안을 볼 수 있나요?')
    assert state['result'] is None
    assert state['fields']['unmodeled_conditions'] == 'equity_budget_share'
    assert '지역별 배정액과 총예산의 범위' in state['clarification']['prompt']
    assert not any(key.endswith('_pct') for key in state['fields'])
    revised = ask('주민 수가 적어도 노출 농도가 높은 동네는 포함해주세요.',state)
    assert revised['result'] is None
    assert revised['fields']['unmodeled_conditions'] == 'equity_budget_share'
    assert revised['fields']['region'] == '29200'


def test_unclear_mass_in_guidance_does_not_become_minimum_reduction(monkeypatch):
    text='지원 목표의 PM2.5 10kg이라는 항목을 검토 중이에요.'
    stub(monkeypatch,'portfolio',('pm25_minimum_tonnes',.01,'목표의 PM2.5 10kg'))
    state = ask(text)
    assert state['result'] is None
    assert 'pm25_minimum_tonnes' not in state['fields']
    assert any(p['key']=='pm25_minimum_tonnes' and p['status']=='ignored' for p in state['extraction']['proposals'])


def test_guard_still_allows_supported_suggestion_with_explicit_evidence():
    from clicomap.assistant.portfolio_parse import supports_suggested_route

    assert supports_suggested_route('질소산화물 최소100kg',{'objective':'min_cost','nox_minimum_tonnes':.1})
    assert not supports_suggested_route('질소산화물은 얼마?',{'portfolio_goal':'NOx','view_purpose':'effects'})
    assert not supports_suggested_route('공장 설비 비용',{'execution_scope':'outside_supported_menu','execution_focus':'vehicle'})
