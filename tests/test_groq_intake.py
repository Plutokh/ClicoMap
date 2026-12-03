import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation_parse import local,llm_patch


@pytest.mark.parametrize('inferred', ['tradeoffs','NOx'])
def test_displaying_two_pollutants_keeps_both_policy_candidates_and_valid_ai_inputs(monkeypatch, inferred):
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.dashboard.answer_presentation import result_sections
    from clicomap.reporting.calculation_record import build
    from municipal_support import resources

    data=resources()
    question=('서울 강남구에서 이틀 동안 운행제한과 사업장 가동조정을 비교해줘. '
              '예산 5천만원으로 직접 PM2.5와 NOx를 같이 보고 싶어요.')
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs: {'route':'comparison','updates':[
        {'key':'region','value':'11680','quote':'서울 강남구'},
        {'key':'days','value':2,'quote':'이틀 동안'},
        {'key':'portfolio_goal','value':inferred,'quote':'PM2.5와 NOx를 같이 보고 싶어요'}]})
    state=respond(None,question,data,use_llm=True,config=object())
    assert not state['extraction'].get('failure_code') and applied_ai_inputs(state)==2
    assert 'portfolio_goal' not in state['fields'] and 'primary_pollutant' not in state['fields']
    assert state['fields']['joint_review_species']=='PM2.5|NOx' and 'policy' not in state['fields']
    state=respond(state,'기간만 사흘로 바꿔주세요.',data)
    state=respond(state,'차량 활동 20% 감소, 사업장 활동 10% 감소로 계산해줘.',data)
    result=state['result']
    validate_result(result)
    assert result['document']['request']['days']==3
    assert {row['id'] for row in result['document']['candidates']}=={'vehicle_restriction','industrial_operation'}
    inputs,equations,outputs=build(result)
    expected={kind+' '+species for kind in ('차량 운행제한','사업장 가동조정') for species in ('PM2.5','NOx')}
    assert {row.label for row in inputs}=={row.label for row in equations}=={row.label for row in outputs}==expected
    assert all('×' in row.expression and '÷ 100' in row.expression for row in equations)
    assert {row.label:row.analysis_value for row in equations}=={row.label:row.expression for row in outputs}
    body,notes=result_sections(result)
    assert all(label in body for label in ('차량 운행제한','사업장 가동조정','PM2.5','NOx','kg 감소'))
    assert any('조건부 추정' in note for note in notes)
    if inferred=='tradeoffs':
        from streamlit.testing.v1 import AppTest

        app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                                'render(st.session_state["comparison_state"])',default_timeout=30)
        app.session_state['comparison_state']=state
        app.run()
        assert not app.exception
        record=next(element.proto.body for element in app.get('html') if 'cw-calculation-record' in element.proto.body)
        assert all(label in record for label in ('실제 적용값','숫자를 대입한 식','분석 화면 결과',*expected))


def test_specialized_calculation_does_not_send_the_result_to_llm(monkeypatch):
    from clicomap.assistant.conversation import respond

    def unexpected(*args, **kwargs):
        pytest.fail('A locally unambiguous input must not trigger a result selection call')

    monkeypatch.setattr(provider, 'request_json', unexpected)
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    question = '두 조치를 동시에 시행하면 며칠 가능해요? 각각 하루 1천만원, 2천만원이면 예산 1억원입니다.'
    basic = respond(None, question, {'regions': []})
    state = respond(None, question, {'regions': []}, use_llm=True, config=config)
    assert state['result'] == basic['result']
    assert state['messages'] == basic['messages']
    assert 'ai_reply' not in state
    assert next(item['value'] for item in state['result']['metrics'] if item['label']=='남는 예산') == 10_000_000


def test_physical_input_override_keeps_the_portfolio_scope_and_recalculates_dependencies():
    from clicomap.assistant.conversation import respond
    from clicomap.reporting.model_input_policy import rows
    from portfolio_support import resources

    data=resources()
    state=None
    for question in ('NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘','서울 강남구','3년 투자로 검토','공개 근거·대용값으로 예비 비교'):
        state=respond(state,question,data,today='2026-11-18')
    first=state['result']
    after=respond(state,'버스 평균속도를 25km/h로 바꿔줘.',data,today='2026-11-18')['result']
    assert first['kind']==after['kind']=='requirements'
    output=first['document']; changed=after['document']
    assert {**output['request'], 'speed_kmh':25.0, 'question':changed['request']['question']}==changed['request']
    assert changed['request']['question'].endswith('버스 평균속도를 25km/h로 바꿔줘.')
    before_units=output['unit_response']; after_units=changed['unit_response']
    assert after_units['resolved']['speeds_kmh']==[25.0] and before_units['bus_detail']!=after_units['bus_detail']
    assert before_units['boiler_detail']==after_units['boiler_detail']
    before_speed=next(row for row in rows(first) if row['입력·변수']=='버스 속도')
    after_speed=next(row for row in rows(after) if row['입력·변수']=='버스 속도')
    assert before_speed['처리 방식']=='예비 검토 가정' and after_speed['현재 적용']=='25km/h'
    assert after_speed['처리 방식']=='요청값'


def test_groq_resolves_the_named_cost_edit_against_the_preceding_actions(monkeypatch):
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    r = {'regions': []}
    first = respond(None, '차량 운행제한은 하루 1,000만원, 공장 가동조정은 하루 2,000만원입니다. 예산은 1억5천만원입니다. 같이 하면 며칠인가요?', r)
    wording = '공장 쪽 일당을 2,500만원으로 올려줘.'
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')

    def extraction(instructions, payload, schema, **kwargs):
        assert {row['id'] for row in payload['actions']} == {'traffic', 'industry'}
        return {'action': 'industry'}

    monkeypatch.setattr(provider, 'request_json', extraction)
    updated = respond(first, wording, r, use_llm=True, config=config)
    assert applied_ai_inputs(updated) == 1
    assert updated['fields']['daily_costs_krw'] == [10_000_000, 25_000_000]
    assert updated['result']['metrics'][0]['value'] == 4

    held = respond(updated, '일당을 3,000만원으로 바꿔줘.', r, use_llm=True, config=config)
    assert held['result'] is None and held['fields']['daily_costs_krw'] == updated['fields']['daily_costs_krw']
    assert '조치 이름' in held['clarification']['prompt']


def test_ai_can_apply_an_explicit_yes_to_the_offered_assumptions(monkeypatch):
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.assistant.grounded_reply import applied_ai_inputs, confirmed_choice
    from clicomap.assistant.portfolio_parse import CONFIRM
    from clicomap.reporting.calculation_record import build
    from portfolio_support import resources

    data = resources()
    state = None
    for question in ('NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘', '서울 강남구', '3년 투자로 검토'):
        state = respond(state, question, data, today='2026-11-12')
    assert CONFIRM in state['clarification']['choices']
    calls = []

    def choose(instructions, payload, schema, **kwargs):
        calls.append(payload)
        return {'accepted': True}

    monkeypatch.setattr(provider, 'request_json', choose)
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    wording = '네, 그 조건으로 계산해 주세요.'
    assert confirmed_choice(state, '아니요, 다른 가정을 보고 싶어요.', config) is None
    result = respond(state, wording, data, use_llm=True, config=config, today='2026-11-12')
    assert len(calls) == 1 and calls[0]['question'] == wording
    assert applied_ai_inputs(result) == 1
    assert result['messages'][-2]['content'] == wording
    assert result['result'] == respond(state, CONFIRM, data, today='2026-11-12')['result']
    validate_result(result['result'])
    inputs, equations, outputs = build(result['result'])
    assert inputs[0].expression.endswith('3년')
    assert inputs[1].expression == 'NOx 100kg 이상'
    assert equations[0].analysis_value == '15,775,000 원'
    assert any('목표 100kg' in item.expression for item in outputs)
    monkeypatch.setattr(provider, 'request_json', lambda *args, **kwargs: {'accepted': False})
    held = respond(state, wording, data, use_llm=True, config=config, today='2026-11-12')
    assert held['route'] == state['route'] and held['fields'] == state['fields']
    assert held['clarification'] == state['clarification'] and held['result'] is None


def test_ai_can_select_an_offered_rule_by_ordinal_without_switching_rules_on_mismatch(monkeypatch):
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from portfolio_support import resources

    data = resources()
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    question = ('울산 남구 2026년 1월부터 2월까지 보관 예측으로 PM2.5 35µg/m³ 초과 때만 차량 운행제한을 시행해줘. '
                '전날 관측까지 사용, 예산 1억원, 일당 2천만원.')
    opened = respond(None, question, data, today='2026-11-12')
    assert opened['clarification']['choices'][1] == '예측 상한 기준'

    def choose(instructions, payload, schema, **kwargs):
        assert payload['options'][1]['label'] == '예측 상한 기준'
        assert payload['question'] == '두 번째로 해 주세요.'
        return {'choice_number': 2}

    monkeypatch.setattr(provider, 'request_json', choose)
    s = respond(opened, '두 번째로 해 주세요.', data, use_llm=True, config=config, today='2026-11-12')
    assert applied_ai_inputs(s) == 1 and s['messages'][-2]['content'] == '두 번째로 해 주세요.'
    assert s['result']['document']['decision']['rule'] == 'upper'

    monkeypatch.setattr(provider, 'request_json', lambda *args, **kwargs: {'choice_number': 1})
    held = respond(opened, '두 번째로 해 주세요.', data, use_llm=True, config=config, today='2026-11-12')
    assert held['result'] is None and held['clarification'] == opened['clarification']
    assert held['extraction']['failure_code'] == 'choice_not_confirmed'


def test_grounding_recheck_uses_the_original_text_and_never_accepts_the_wrong_money(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import _extract_with_recheck

    requests = []
    def choose(instructions, payload, schema, **kwargs):
        requests.append(payload)
        return {'route': 'portfolio', 'updates': [{'key': 'objective',
                'value': 'max_reduction' if 'previous_validation' in payload else 'min_cost',
                'quote': '최대한 줄이려면'}]}

    monkeypatch.setattr(provider, 'request_json', choose)
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    audit = []
    question = 'NOx를 최대한 줄이려면 뭐부터 해야 해?'
    assert _extract_with_recheck(question, {}, [], config, audit) == ('portfolio', {'objective':'max_reduction'})
    assert [request['question'] for request in requests] == [question, question]
    assert requests[1]['previous_validation'][0]['key'] == 'objective'


@pytest.mark.parametrize('text',[
    'NOx를 최대한 줄이려면 뭐부터 해야 해?',
    'NOx를 가장 많이 줄이는 조합을 찾을 수 있나요?',
    '예산 안에서 가장 많이 줄여줘',
    'NOx 감축량을 최대화해줘',
])
def test_plain_maximum_reduction_phrases_have_explicit_objective(text):
    assert local(text,[])[1]['objective']=='max_reduction'


def test_wrong_live_observed_ai_cost_objective_is_still_rejected(monkeypatch):
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:dict(route='portfolio',updates=[dict(key='objective',value='min_cost',quote='최대한 줄이려면')]))
    with pytest.raises(ValueError):llm_patch('NOx를 최대한 줄이려면 뭐부터 해야 해?',{},[],None)


def test_grounded_maximum_reduction_from_same_phrase_is_accepted(monkeypatch):
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:dict(route='portfolio',updates=[dict(key='objective',value='max_reduction',quote='최대한 줄이려면')]))
    assert llm_patch('NOx를 최대한 줄이려면 뭐부터 해야 해?',{},[],None)[1]==dict(objective='max_reduction')


def test_budget_amount_alone_does_not_set_objective():
    assert 'objective' not in local('최대 예산은5억원이야',[])[1]


def test_implicit_eok_budget_is_normalized_and_grounded():
    from clicomap.assistant.extraction_grounding import grounded_numeric, money_amounts
    from clicomap.assistant.novice_language import budget

    question = '인천 남동구에서 12억으로 집진기와 전기 화물차에 반씩 쓸지 고민이에요.'
    assert budget(question) == 1200
    assert grounded_numeric('budget_million', 1200, '12억', question)
    assert not grounded_numeric('budget_million', 12, '12억', question)
    assert money_amounts('1억 5천만 원') == [150]


def test_operating_rates_are_distinct_from_a_short_policy_horizon():
    from clicomap.assistant.extraction_grounding import grounded_numeric
    from clicomap.assistant.traffic_intake import short_period

    assert short_period('하루 주행거리가 긴 평택 항만 화물차') == (None, None)
    assert short_period('연 20일은 실제 운행일수예요.') == (None, None)
    assert not grounded_numeric('days', 20, '연 20일은 실제 운행일수예요.', '연 20일은 실제 운행일수예요.')
    assert not grounded_numeric('days', 20, '20일', '연 20일은 실제 운행일수예요.')
    assert grounded_numeric('days', 20, '20일 동안', '연 20일은 운행일수이고 20일 동안 정책을 시행합니다.')
    assert short_period('이틀간은 하루 평균 주행거리가 긴 차를 제한해줘.') == (2, None)


@pytest.mark.parametrize(('value', 'quote', 'question', 'expected'), [
    (2, '이틀 동안', '울산 남구에서 이틀 동안 운행제한을 검토해 주세요.', True),
    (3, '이틀 동안', '울산 남구에서 이틀 동안 운행제한을 검토해 주세요.', False),
    (2, '이틀', '이틀이 아니라 사흘 동안 시행합니다.', False),
    (3, '사흘 동안', '이틀이 아니라 사흘 동안 시행합니다.', True),
    (2, '2일', '11월 2일에 시작하고 이틀 동안 시행합니다.', False),
    (2, '2일 동안', '11월 2일에 시작하고 2일 동안 시행합니다.', True),
])
def test_day_extraction_matches_the_current_literal_policy_duration(value, quote, question, expected):
    from clicomap.assistant.extraction_grounding import grounded_numeric

    assert grounded_numeric('days', value, quote, question) is expected


def test_shared_power_constraint_keeps_the_answer_in_the_requested_comparison():
    from clicomap.assistant.constraint_intake import actions
    from clicomap.assistant.conversation import respond
    from portfolio_support import resources

    question = '항만 전기화와 차량 저공해 지원이 같은 전력 설비를 씁니다. 전력 인입 용량을 넘지 않으면서 NOx를 가장 많이 줄이는 조합을 찾을 수 있나요?'
    assert 'electric_capacity' in actions(question)[0]
    state = respond(None, question, resources())
    assert state['route']=='shared_power'
    assert '시간대별 기존 부하' in state['messages'][-1]['content'] and state['result'] is None


def test_joint_emissions_confirmation_keeps_region_and_the_other_pollutant():
    from clicomap.assistant.conversation import respond
    from portfolio_support import resources

    data = resources()
    first = respond(None, '서울 강남구에서 직접 나오는 먼지와 질소산화물을 같이 줄이고 싶어요.', data)
    assert 'PM2.5, PM10, 총먼지' in first['clarification']['prompt']
    answer = respond(first, '직접 배출 PM2.5예요.', data)
    assert answer['fields']['joint_review_species'] == 'NOx|PM2.5'
    assert answer['fields']['region'] == first['fields']['region']
    assert '평가 기간' in answer['clarification']['prompt']
    assert 'NOx, PM2.5를 함께' in answer['messages'][-1]['content']


def test_industrial_maintenance_uses_per_site_cap_and_preserves_the_separate_comparison():
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.reporting.calculation_record import build
    from portfolio_support import resources

    data = resources()
    initial = respond(None, '경북 구미시입니다. 도금단지 방지시설 공동관리 사업에 소규모 공장 14곳이 참여합니다. '
                             '공동 정비팀을 둘지, 업체별 자체 수리비를 보조할지 같은 기준으로 비교해주세요.', data)
    assert '업체당 정비비 상한' in initial['clarification']['prompt']
    answer = respond(initial, '정비비 한도는 업체당 600만원입니다.', data)
    result = answer['result']
    assert result['metrics'][0]['value'] == 84_000_000
    assert '공동 정비팀 운영비' in result['summary']
    assert build(result)[1][0].expression == '14 × 6,000,000'
    validate_result(result)
    ambiguous = respond(answer, '업체당 600만원에서 700만원 사이입니다.', data)
    assert not ambiguous['result'] and '상한은 얼마인가요?' in ambiguous['clarification']['prompt']


def test_year_only_start_is_clarified_without_using_todays_date():
    _,fields,issues=local('2027년부터 3년 동안이야.',[],today='2026-11-05',portfolio_context=True)
    assert fields['years']==3 and fields['year']==2027 and 'start' not in fields
    assert any('연·월·일' in str(issue) for issue in issues)


@pytest.mark.parametrize('text',['2027년 1월 1일부터 시작해줘.','2027년1월1일부터 2027-01-03까지'])
def test_korean_full_dates_are_grounded_calendar_inputs(text):
    _,fields,issues=local(text,[])
    assert fields['start']=='2027-01-01' and not issues
    if '까지' in text:assert fields['days']==3


def test_invalid_korean_date_is_not_filled_with_a_default():
    _,fields,issues=local('2027년2월30일부터 시작해줘',[])
    assert 'start' not in fields and any('달력에 없는 날짜' in str(issue) for issue in issues)


def test_preparation_particle_does_not_replace_three_year_evaluation_with_six_months():
    from clicomap.assistant.pathway_conversation import try_respond
    question='서울 강남구에서2027년1월부터 보일러 지원을3년간 첫해1억원, 둘째 해2억원, 셋째 해3억원으로 늘려줘. 설치 준비에6개월이 걸려.'
    state=try_respond(None,question,dict(regions=[dict(code='11680',name='서울특별시 강남구')]),today='2026-11-05')
    d=state['fields']['pathway_draft']
    assert d['years']==3 and d['timing']['lead_months']==6
    assert d['annual_budgets']=={0:100_000_000,1:200_000_000,2:300_000_000}
