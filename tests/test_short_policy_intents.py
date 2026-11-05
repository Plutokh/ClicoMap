"""Short real-user entries must recover through clarification, including AI failure.

The public coefficients are conditional evidence, never synthetic field outcomes.
These tests exercise the actual conversation adapter without a live API or browser.
"""
import pytest

from clicomap.assistant import conversation
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.portfolio_parse import CONFIRM
from portfolio_support import resources


TODAY = '2026-10-28'
TARGET = 'NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘'
READY = '서울 강남구에서 예산1억원으로 3년 NOx를 가장 많이 줄이는 정책을 추천해줘. 버스최대3대, 보일러최대60대'


def ask(state, text, material, **options):
    return respond(state, text, material, today=TODAY, **options)


def diagnostic(state):
    return dict(route=state['route'], fields=state['fields'],
                clarification=state['clarification'], message=state['messages'][-1])


def prompt(state, phrase):
    assert state['result'] is None, diagnostic(state)
    assert state['route'] == 'portfolio', diagnostic(state)
    assert phrase in state['clarification']['prompt'], diagnostic(state)


def confirm(state, material):
    assert state['result'] is None and CONFIRM in state['clarification']['choices'], diagnostic(state)
    state = ask(state, CONFIRM, material)
    assert state['result'], diagnostic(state)
    return state


def ready(material):
    return confirm(ask(new_state(), READY, material), material)


def test_short_minimum_public_funding_recovers_region_period_budget_and_target():
    material = resources()
    state = ask(new_state(), TARGET, material)
    prompt(state, '시군구')
    assert state['fields']['objective'] == 'min_cost'
    assert state['fields']['nox_minimum_tonnes'] == pytest.approx(.1)
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    state = ask(state, '3년', material)
    prompt(state, '예산')
    state = confirm(ask(state, '1억원', material), material)
    doc = state['result']['document']
    assert doc['request']['mode'] == 'min_cost'
    assert doc['request']['minimum_tonnes'] == {'NOx': pytest.approx(.1)}
    assert doc['request']['goal'] == 'NOx'
    assert doc['request']['region'] == '11680'
    assert doc['candidates'][0]['quantities'] == [1, 0]


def test_short_budget_maximum_entry_recovers_without_requiring_a_template():
    material = resources()
    state = ask(new_state(), '예산5천만원으로 NOx를 가장 많이 줄이고 싶어', material)
    prompt(state, '시군구')
    assert state['fields']['budget_million'] == 50
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    state = confirm(ask(state, '3년', material), material)
    doc = state['result']['document']
    assert doc['request']['mode'] == 'max_reduction'
    assert doc['request']['budget_krw'] == 50_000_000
    assert doc['request']['goal'] == 'NOx'
    assert doc['candidates'][0]['public_cost_krw'] <= 50_000_000


def test_short_fixed_quantities_recover_without_inventing_a_budget_or_optimization():
    material = resources()
    state = ask(new_state(), '버스3대와 보일러60대를 설치하면 NOx가 얼마나 줄어?', material)
    prompt(state, '시군구')
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    state = confirm(ask(state, '3년', material), material)
    doc = state['result']['document']
    assert doc['model'] == 'fixed_execution_effects_v1'
    assert doc['candidates'][0]['quantities'] == [3, 60]
    assert doc['request']['budget_krw'] is None
    assert doc['best_ids'] == []
    assert [row['quantity'] for row in doc['policy_contributions']] == [3, 60]


def test_short_minimum_funding_with_missing_target_can_complete_the_target_later():
    material = resources()
    state = ask(new_state(), '가장 적은 공공지원금으로 정책을 실행하고 싶어', material)
    prompt(state, '시군구')
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    state = ask(state, '3년', material)
    prompt(state, '우선 물질')
    assert not state['result'] and state['route'] == 'portfolio', diagnostic(state)
    state = confirm(ask(state, 'NOx 최소100kg', material), material)
    assert state['result']['document']['request']['mode'] == 'min_cost'
    assert state['result']['document']['request']['minimum_tonnes'] == {'NOx': pytest.approx(.1)}
    assert state['result']['document']['request']['budget_krw'] is None


def test_existing_context_retains_region_period_budget_for_short_target_followup():
    material = resources()
    state = ask(ready(material), TARGET, material)
    assert state['result'], diagnostic(state)
    request = state['result']['document']['request']
    assert (request['region'], request['years'], request['budget_krw']) == ('11680', 3, 100_000_000)
    assert request['mode'] == 'min_cost' and request['minimum_tonnes']['NOx'] == pytest.approx(.1)
    assert state['result']['document']['candidates'][0]['quantities'] == [1, 0]


def test_budget_clarification_retains_context_until_an_explicit_currency_unit():
    material = resources()
    state = ask(ready(material), '예산을 줄여줘', material)
    prompt(state, '예산')
    for text in ('50', '5천', '오천'):
        state = ask(state, text, material)
        prompt(state, '단위')
        assert state['fields']['region'] == '11680'
        assert state['fields']['years'] == 3
        assert state['pending_recheck']['keys'] == ['budget_million']
    state = ask(state, '5천만원', material)
    assert state['result'], diagnostic(state)
    request = state['result']['document']['request']
    assert (request['region'], request['years'], request['budget_krw']) == ('11680', 3, 50_000_000)


def test_incomplete_region_keeps_short_target_until_full_location_is_supplied():
    material = resources()
    state = ask(new_state(), TARGET, material)
    prompt(state, '시군구')
    state = ask(state, '서울', material)
    assert not state['result'] and state['route'] == 'portfolio', diagnostic(state)
    assert state['fields']['objective'] == 'min_cost'
    assert state['fields']['nox_minimum_tonnes'] == pytest.approx(.1)
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    assert state['fields']['region'] == '11680'


@pytest.mark.parametrize('financial_phrase', ['전체 사업비', '구비만'])
def test_unavailable_cost_boundary_is_not_silently_replaced_with_subsidy(financial_phrase):
    material = resources()
    state = ask(new_state(), f'서울 강남구 3년 {financial_phrase} 예산1억원으로 NOx를 가장 많이 줄이는 정책 조합', material)
    assert not state['result'] and state['route'] == 'portfolio', diagnostic(state)
    assert '합산 공공지원금 예산으로 검토' in state['clarification']['choices'], diagnostic(state)
    state = ask(state, CONFIRM, material)
    assert not state['result'], diagnostic(state)
    assert '합산 공공지원금 예산으로 검토' in state['clarification']['choices'], diagnostic(state)
    state = ask(state, '합산 공공지원금 예산으로 검토', material)
    if not state['result']:
        state = confirm(state, material)
    assert state['result']['document']['request']['budget_scope'] == 'public_support_reserve'


def test_short_unsupported_species_target_requires_effect_evidence_instead_of_zero():
    material = resources()
    state = ask(new_state(), 'NH3 최소100kg을 가장 적은 공공지원금으로 달성해줘', material)
    prompt(state, '시군구')
    state = ask(state, '서울 강남구', material)
    state = ask(state, '3년', material)
    state = ask(state, '예산1억원', material)
    assert state['route'] == 'portfolio' and not state['result'], diagnostic(state)
    assert '효과 근거' in state['clarification']['prompt'], diagnostic(state)
    assert state['fields']['nh3_minimum_tonnes'] == pytest.approx(.1)


def test_short_target_survives_ai_failure_and_recovers_with_local_replies(monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError('synthetic offline adapter; no network attempted')

    monkeypatch.setattr(conversation, 'llm_patch', unavailable)
    material = resources()
    state = ask(new_state(), TARGET, material, use_llm=True, config=object())
    prompt(state, '시군구')
    assert state['extraction']['interpreter'] == 'local_fallback'
    assert state['extraction']['failure_code'] == 'connection'
    assert state['extraction']['local_updates']['nox_minimum_tonnes'] == pytest.approx(.1)
    assert '로컬' in state['messages'][-1]['content']
    for text in ('서울 강남구', '3년', '1억원'):
        state = ask(state, text, material, use_llm=True, config=object())
        assert state['route'] == 'portfolio', diagnostic(state)
    state = confirm(state, material)
    assert state['result']['document']['request']['mode'] == 'min_cost'
    assert state['result']['document']['request']['minimum_tonnes']['NOx'] == pytest.approx(.1)


def test_short_context_update_survives_ai_failure_without_erasing_supported_conditions(monkeypatch):
    material = resources()
    state = ready(material)

    def unavailable(*args, **kwargs):
        raise ValueError('synthetic invalid response; no network attempted')

    monkeypatch.setattr(conversation, 'llm_patch', unavailable)
    state = ask(state, '예산은 5천만원으로 줄여줘', material, use_llm=True, config=object())
    assert state['result'], diagnostic(state)
    assert state['extraction']['interpreter'] == 'local_fallback'
    request = state['result']['document']['request']
    assert (request['region'], request['years'], request['budget_krw'], request['goal']) == ('11680', 3, 50_000_000, 'NOx')
    assert state['result']['document']['candidates'][0]['quantities'] == [3, 4]
