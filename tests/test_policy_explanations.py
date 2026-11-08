from copy import deepcopy
import json
from pathlib import Path
import pytest
from clicomap.assistant.conversation import new_state,respond,_respond
from clicomap.assistant.policy_explanations import classify,mixed
from clicomap.assistant.portfolio_parse import CONFIRM
from inventory_proxy_support import resources


BASE=Path(__file__).resolve().parents[1]/'data/evaluations/2026-10-29/explanation-purpose-review'
PURPOSE=json.loads((BASE/'purpose-questions.json').read_text('utf8'))['questions']
MIXED=json.loads((BASE/'mixed-questions.json').read_text('utf8'))['cases']
AMBIGUOUS=json.loads((BASE/'ambiguity-questions.json').read_text('utf8'))['cases']
CHANGES=json.loads((BASE/'condition-change-questions.json').read_text('utf8'))['cases']


@pytest.mark.parametrize('question',PURPOSE,ids=lambda q:q['id'])
def test_prior_purpose_cases_are_source_bound_and_do_not_hijack_numeric_questions(question):
    text=question['question'];card=classify(text)
    assert card==question['expected']
    r=resources();s=respond(new_state(),text,r,today='2026-10-29')
    if card is None:
        if question['id']=='X31':
            assert s['route']=='forecast' and not s['result']
            assert '연간 미래 농도 전망' in s['clarification']['prompt']
            s=respond(s,'서울 강남구',r,today='2026-10-29')
            assert not s['result'] and '같은 날짜' in s['clarification']['prompt']
            assert 'review_window' not in s['forecast_context']
        else:assert s==_respond(new_state(),text,r,today='2026-10-29')
    else:
        assert s['explanation']['card']==card and not s['result']
        assert '근거:' in s['messages'][-1]['content'] or card=='combined_heat_measures'
        assert '자료' in s['messages'][-1]['content']


@pytest.mark.parametrize('question',MIXED,ids=lambda q:q['id'])
def test_mixed_questions_keep_actual_calculation_request(question):
    text=question['text'];r=resources();card=classify(text)
    if question['kind']=='concept':assert card and not mixed(text)
    if question['kind']=='numeric':assert not card
    if question['kind']=='mixed':
        assert mixed(text)
        actual=respond(new_state(),text,r,today='2026-10-29')
        original=_respond(new_state(),text,r,today='2026-10-29')
        for key in ('route','fields','result','clarification','question','pending_recheck'):
            assert actual.get(key)==original.get(key),(question['id'],key)
        if card:assert '이어지는 계산·확인' in actual['messages'][-1]['content']


@pytest.mark.parametrize('question',AMBIGUOUS,ids=lambda q:q['id'])
def test_new_ambiguous_mixed_questions_do_not_lose_the_numeric_request(question):
    text=question['text'];r=resources();assert classify(text)
    assert mixed(text)==(question['intent']=='mixed')
    if mixed(text):
        actual=respond(new_state(),text,r,today='2026-10-29')
        native=_respond(new_state(),text,r,today='2026-10-29')
        for key in ('route','fields','result','clarification','question','pending_recheck'):
            assert actual.get(key)==native.get(key),(question['id'],key)


@pytest.mark.parametrize('question',CHANGES,ids=lambda q:q['id'])
def test_explanations_do_not_drop_explicit_condition_changes(question):
    r=resources();text=question['text'];assert classify(text)
    assert mixed(text)==(question['intent']=='mixed')
    prior=respond(new_state(),'서울 강남구에서 3년간 예산 5천만원으로 NOx를 가장 많이 줄일 조합을 알려줘.',r,today='2026-10-29')
    actual=respond(prior,text,r,today='2026-10-29')
    if question['intent']=='mixed':
        native=_respond(prior,text,r,today='2026-10-29')
        for key in ('route','fields','result','clarification','question','pending_recheck'):
            assert actual.get(key)==native.get(key),(question['id'],key)
        assert actual['explanation']['numeric_request_preserved']
        if question['id']=='A01':assert actual['fields']['budget_million']==100
        if question['id']=='A02':assert actual['fields']['years']==2
        if question['id']=='A03':assert 'region' not in actual['fields'] and actual['clarification']
    else:
        assert actual['fields']==prior['fields']
        assert not actual['explanation']['numeric_request_preserved']


def test_pure_explanation_preserves_prior_pending_conditions_and_continues():
    r=resources();s=respond(new_state(),'서울 강남구에서 3년간 예산 5천만원으로 NOx를 가장 많이 줄일 조합을 알려줘.',r,today='2026-10-29')
    old=deepcopy(s);s=respond(s,'암모니아와 질소산화물을 같이 줄이면 효과를 단순히 더하면 되나요?',r,today='2026-10-29')
    assert s['fields']==old['fields'] and s['route']==old['route'] and s.get('pending_recheck')==old.get('pending_recheck')
    assert s['clarification']['prompt']==old['clarification']['prompt'] and s['clarification']['choices']==old['clarification']['choices']
    s=respond(s,CONFIRM,r,today='2026-10-29')
    assert s['result'] and s['result']['document']['request']['budget_krw']==50_000_000
    assert 'explanation' not in s


def test_road_collection_is_not_misrepresented_as_observed_airborne_impact():
    r=resources();s=respond(new_state(),'도로청소로 모은 먼지 무게를 대기 중 미세먼지 감축량이라고 써도 되나요?',r,today='2026-10-29')
    assert not s['result'] and s['explanation']['card']=='road_collection_boundary'
    assert '같다고 볼 수는 없습니다' in s['messages'][-1]['content'] and '서울연구원' in s['messages'][-1]['content']


def test_new_numeric_request_after_standalone_explanation_starts_with_its_own_scope():
    r=resources();s=respond(new_state(),'공사장 주변 PM10이 줄었다는 측정만으로 시 전체 초미세먼지 감축량을 계산해도 되나요?',r,today='2026-10-29')
    assert s['question']==''
    q='서울 강남구 1년 예산 5천만원으로 NOx를 최대한 줄여줘.'
    s=respond(s,q,r,today='2026-10-29')
    assert s['question']==q and s['fields']['budget_million']==50
    assert '공사장' not in s['question']


def test_combined_heat_explanation_scope_survives_history_and_new_policy_can_replace_it():
    from clicomap.dashboard.conversation_history import snapshot
    r=resources();s=respond(new_state(),'보일러 교체와 주택 단열 보강을 같이 하면 효과를 두 번 계산하게 되나요?',r,today='2026-10-29')
    assert s['explanation_only_scope']=='combined_heat_measures'
    restored=snapshot(s,{},s['messages'])['state']
    assert restored['fields']['execution_scope']=='outside_supported_menu'
    for q in ('서울 강남구','3년 동안','예산 5천만원'):
        restored=respond(restored,q,r,today='2026-10-29')
        assert not restored['result'] and restored['fields']['execution_scope']=='outside_supported_menu'
    restored=respond(restored,'새 질문입니다. 서울 강남구에서 차량 운행제한을 이틀 시행해줘.',r,today='2026-10-29')
    assert not restored['fields'].get('execution_scope') and not restored.get('explanation_only_scope')
    assert restored['fields']['policy']=='vehicle_restriction'


def test_pure_explanation_never_calls_provider(monkeypatch):
    from clicomap.assistant import provider
    def fail(*args,**kwargs):raise AssertionError('provider should not be called for sourced explanation')
    monkeypatch.setattr(provider,'request_json',fail)
    s=respond(new_state(),'NOx와 암모니아를 줄인 양을 PM2.5 저감량으로 그냥 합쳐도 되나요?',resources(),use_llm=True,config=object(),today='2026-10-29')
    assert s['explanation']['card']=='precursor_conversion'
