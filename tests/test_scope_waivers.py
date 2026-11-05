"""Explicit waiver intent is distinct from negation, quotation and questions."""
from pathlib import Path
import json
import pytest
from clicomap.assistant.constraint_intake import actions
from clicomap.assistant.decision_context import extract
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.portfolio_parse import CONFIRM
from portfolio_support import resources

CORPUS=json.loads((Path(__file__).resolve().parents[1]/'data/evaluations/2026-10-29/withdrawal_holdouts.json').read_text('utf-8'))['questions']
BASE='서울 강남구에서3년간 예산1억원으로 NOx 최소100kg을 줄이는 정책 조합을 찾아줘. '


@pytest.mark.parametrize('case',CORPUS,ids=lambda q:q['id'])
def test_frozen_withdrawal_phrases_require_affirmative_intent(case):
    pending,released=actions(case['question'])
    assert ('ozone' in released)==case['should_release']
    assert ('ozone' in pending)!=case['should_release']


@pytest.mark.parametrize('text',[
 '건강편익은 빼지 말고 NOx도 비교해줘',
 '건강편익은 제외하지 말아줘',
 '건강편익을 빼고 싶지 않으니 NOx도 비교해줘',
 '건강편익을 제외해줘라는 뜻은 아니야',
 '배출량만으로 평가하지 말고 건강편익도 보여줘',
 '배출량만이 아니라 주민 건강도 중요한 기준이야',
])
def test_negated_health_exclusion_never_becomes_emissions_only(text):
    assert extract(text)=='health'
    s=respond(new_state(),BASE+text,resources(),today='2026-10-29')
    assert not s['result'] and s['fields']['decision_context']=='health'


@pytest.mark.parametrize('text',[
 '건강편익은 빼고 NOx만 비교해줘',
 '건강편익은 제외하고 배출량만 계산해줘',
 '건강편익은 빼고 서울 강남구에서 NOx 최소100kg을 가장 저렴하게 달성해줘',
 '건강편익은 계산하지 말고 NOx만 비교해줘',
 '배출량 기준으로만 별도 검토할게요',
])
def test_explicit_positive_scope_change_remains_usable(text):
    assert extract(text)=='emissions_only'


def test_different_chemical_token_cannot_remove_an_existing_ozone_condition():
    r=resources();s=respond(new_state(),BASE+'O3는 증가하지 않아야 해',r,today='2026-10-29')
    for text in (CONFIRM,'CO3 조건은 이번 계산에서 제외','예산2억원'):
        s=respond(s,text,r,today='2026-10-29')
        assert not s['result'] and s['fields']['unmodeled_conditions']=='ozone'


@pytest.mark.parametrize('question,key',[('고소음은 이번 계산에서 제외','noise'),('개정조례는 이번 계산에서 제외','legislation')])
def test_excluding_a_policy_property_does_not_waive_its_constraint(question,key):
    _,released=actions(question)
    assert key not in released


def test_private_cost_zero_is_a_separate_binding_condition_not_a_public_budget():
    s=respond(new_state(),BASE+'자부담금은0원이어야 해',resources(),today='2026-10-29')
    assert not s['result'] and s['fields']['unmodeled_conditions']=='private_cost'
    assert s['fields']['budget_million']==100


def test_deficit_of_joint_effect_evidence_is_explained_before_proxy_consent():
    r=resources();s=respond(new_state(),'서울 강남구에서3년간 NOx 최소100kg을 가장 적은 공공지원금으로 달성하되 SOx는 증가하지 않도록 해줘',r,today='2026-10-29')
    assert not s['result'] and '효과 근거' in s['clarification']['prompt']
    assert CONFIRM not in s['clarification']['choices']
    assert s['fields']['sox_minimum_tonnes']==0 and 'portfolio_basis' not in s['fields']


def test_site_capacity_reply_is_requested_before_repeating_proxy_confirmation():
    r=resources();s=respond(new_state(),'서울 강남구에서3년간 NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘',r,today='2026-10-29')
    s=respond(s,'현장 물량을 입력할게요',r,today='2026-10-29')
    assert not s['result'] and '상한을 알려주세요' in s['clarification']['prompt']
    assert not s['clarification']['choices']
    s=respond(s,'버스 최대0대 보일러 최대40대',r,today='2026-10-29')
    assert CONFIRM in s['clarification']['choices']
    s=respond(s,CONFIRM,r,today='2026-10-29')
    assert s['result'] and s['result']['document']['best_id'] is None
    assert s['result']['document']['status']=='infeasible_with_declared_bounds'


def test_rejected_emissions_only_purpose_survives_later_budget_and_generic_consent():
    r=resources();s=respond(new_state(),BASE,r,today='2026-10-29')
    s=respond(s,CONFIRM,r,today='2026-10-29');assert s['result']
    for text in ('배출량만으로 평가하지 말아줘','예산2억원',CONFIRM):
        s=respond(s,text,r,today='2026-10-29')
        assert not s['result'] and s['fields']['decision_context']=='criteria_recheck'
    s=respond(s,'주민 건강편익을 우선할게요',r,today='2026-10-29')
    assert not s['result'] and s['fields']['decision_context']=='health'
