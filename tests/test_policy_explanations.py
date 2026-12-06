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


@pytest.mark.parametrize('first,followup,card,expected', [
    ('하루 한 번에서 세 번으로 늘리면 청소차 효과도 그만큼 늘어요?', '비 오는 날은 빼고 출근 전만 운행합니다.',
     'road_weather_schedule', '실제 취소일'),
    ('부두에서 육상전력을 어디에 먼저 연결해야 NOx가 많이 줄까요?', '심야 전기 단가가 더 저렴합니다.',
     'shore_time_tariff', '감축 1kg당 비용'),
    ('비료를 바꿀 때 같은 질소 공급량의 암모니아 배출을 보려면?', '첫해에는 여름 논을 빼주세요.',
     'fertilizer_season_scope', '같은 봄철 필지'),
    ('항만 화물차를 주행거리 순으로 전기차로 교체하는 이유가 뭐야?', '한 대가 실제로 운행하는 날은 연 220일입니다.',
     'freight_operating_days', '단기 정책 시행 일수'),
])
def test_policy_specific_followup_keeps_the_intended_measure(first, followup, card, expected):
    data = resources()
    state = respond(new_state(), first, data)
    answer = respond(state, followup, data)
    assert answer['explanation']['card'] == card
    assert expected in answer['messages'][-1]['content']
    assert answer['result'] is None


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
        elif question['id']=='X25':
            assert s['route']=='home_retrofit'
            assert s['fields']['combined'] and s['fields']['fuel_cost_requested']
            assert not s['result']['metrics']
            assert 'fuel_tariff' in s['result']['document']['work']['missing']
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
        assert actual['messages'][-2]['content']==text
        if question['id'] == 'A05':
            assert actual['route'] == prior['route']
            assert actual['fields'] == {**prior['fields'], 'budget_million': 100.0}
            assert '수거한 먼지 무게' in actual['messages'][-1]['content']
            completed=respond(actual,CONFIRM,r,today='2026-10-29')
            assert completed['result']['document']['request']['budget_krw']==100_000_000
        else:
            native=_respond(prior,text,r,today='2026-10-29')
            for key in ('route','fields','result','clarification','pending_recheck'):
                assert actual.get(key)==native.get(key),(question['id'],key)
            if question['id'] in ('A01','A02'):
                assert actual['question']==prior['question']+'\n추가 조건: '+text.split('? ',1)[1]
            else:
                assert actual.get('question')==native.get('question')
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


def test_residue_transport_keeps_the_round_trip_and_compares_only_distance_charges():
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.reporting.calculation_record import build
    from clicomap.dashboard.policy_workbench import context_facts

    r = {'regions': [{'code': '48270', 'name': '경상남도 밀양시'}]}
    s = respond(None, '경남 밀양시 산림 정비 뒤 나뭇가지를 수거할지 현장 파쇄할지 2년간 운반비와 미세먼지 영향을 비교해줘.', r)
    s = respond(s, '왕복 운반 거리는 42km입니다.', r)
    assert s['fields']['round_trip_km'] == 42 and '총 몇 회' in s['clarification']['prompt']
    assert ('회당 왕복거리', '42 km') in context_facts(s, r['regions'])
    s = respond(s, '연간 총 60회, km당 단가는 1500원입니다.', r)
    assert not s['result'] and 'trips' not in s['fields']
    s = respond(s, '평가 기간에 총 60회입니다.', r)
    result = validate_result(s['result'])
    inputs, equations, outputs = build(result)
    assert any('2년' in item.expression for item in inputs)
    assert '42 × 60 = 2,520km' in equations[0].expression
    assert outputs[0].expression == '3,780,000 원'


def test_short_followups_preserve_the_actual_forecast_window_and_work_shift():
    r = {'regions': [{'code': '26440', 'name': '부산광역시 강서구'}]}
    s = respond(None, '부산 강서구 항만 근로자 작업 조정에 전날 예보를 씁니다. 2025년 2월 PM2.5 예상값 35 초과면 며칠 조정하나요?', r)
    s = respond(s, '평일 오전 근무만 대상이에요.', r)
    assert s['explanation']['card'] == 'work_shift_forecast'
    assert s['fields']['assessment_window'] == ['2025-02-01', '2025-02-28']
    assert s['fields']['work_shift_scope'] == '평일 오전'
    assert s['result'] is None and '시간별 농도' in s['messages'][-1]['content']


def test_forecast_vote_missing_days_request_preserves_the_three_member_comparison():
    r = {'regions': [{'code': '26440', 'name': '부산광역시 강서구'}]}
    s = respond(None, '부산 강서구에서 예보 세 개를 써요. 세 개 중 두 개가 PM2.5 35 초과 예측하면 2025년 2월 대응은 몇 번이에요?', r)
    s = respond(s, '모델 누락일은 표에서 따로 표시해주세요.', r)
    assert not s['result'] and s['fields']['missing_forecast_days'] == '별도 표시'
    assert s['fields']['region'] == '26440' and s['fields']['assessment_window'] == ['2025-02-01', '2025-02-28']
    assert '세 값이 모두 있는 날' in s['messages'][-1]['content']
