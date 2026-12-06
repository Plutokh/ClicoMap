"""Industrial follow-ups must change every requested value or ask before calculating."""
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build
from portfolio_support import resources


OPENING = '여과집진 공개자료 기준으로 총설치비 10억 원, 연 1,976시간 가동하면 5년 동안 총먼지가 얼마나 줄어?'
CONFIG = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')


def ask(text, state=None, **kwargs):
    return respond(state, text, resources(), today='2026-11-18', **kwargs)


def mock_selection(monkeypatch, fail=False):
    calls = []
    def choose(instructions, payload, schema, **kwargs):
        calls.append(payload)
        if 'lead' in schema['properties']:
            return dict(lead=payload['options'][0]['key'])
        if fail:
            return dict(operation='apply', input_ids=[payload['source_inputs'][0]['id']])
        return dict(operation='apply', input_ids=[item['id'] for item in payload['source_inputs']])
    monkeypatch.setattr(provider, 'request_json', choose)
    return calls


def test_installation_alias_and_compound_edit_reach_real_fields_with_and_without_ai(monkeypatch):
    calls = mock_selection(monkeypatch)
    original = ask(OPENING)
    saved = deepcopy(original)
    for ai in (False, True):
        state = ask('다른 조건은 그대로 두고 가동시간을 연 1000시간으로 줄이면?', original, use_llm=ai, config=CONFIG)
        state = ask('설치비는 7억5천만원, 평가기간은 3년으로 같이 조정해줘', state, use_llm=ai, config=CONFIG)
        assert state['fields']['installation_krw'] == 750_000_000
        assert state['fields']['hours_per_year'] == 1000
        assert state['fields']['requested_years'] == 3
        expected = 111.5 * .75 * (1000/1976) * (3/13)
        assert state['result']['metrics'][-1]['value'] == pytest.approx(expected)
        validate_result(state['result'])
        if ai:
            assert applied_ai_inputs(state) == 2
            assert all(item['status'] == 'accepted' for item in state['extraction']['proposals'])
    assert original == saved
    assert len(calls) == 2


@pytest.mark.parametrize('question,hours', [
    ('연간 가동시간을 현재의 두 배로 하고 기간은 유지해줘', 3952),
    ('가동시간을 현재의 절반으로 바꿔줘', 988),
    ('가동시간은 현재의 0.5배로', 988),
    ('가동시간을 절반으로 바꿔줘', 988),
    ('가동시간을 반으로 바꿔줘', 988),
])
def test_relative_input_is_saved_with_arithmetic_and_analysis_equivalence(monkeypatch, question, hours):
    mock_selection(monkeypatch)
    original = ask(OPENING)
    state = ask(question, original, use_llm=True, config=CONFIG)
    assert state['fields']['hours_per_year'] == hours
    assert applied_ai_inputs(state) == 1
    validate_result(state['result'])
    columns = build(state['result'])
    assert any('입력 변환' in row.label and f'= {hours:,} 시간' in row.expression for row in columns[1])
    assert any('1,976' in row.expression for row in columns[0])
    assert any('1,000,000,000' in row.expression and '111.5' in row.expression for row in columns[1])
    assert state['result']['metrics'][-1]['value'] == pytest.approx(111.5*hours/1976*5/13)


def test_incomplete_ai_selection_does_not_apply_either_edit_and_feedback_is_specific(monkeypatch):
    calls = mock_selection(monkeypatch, fail=True)
    original = ask(OPENING)
    state = ask('설치비는 7억5천만원, 평가기간은 3년으로 같이 조정해줘', original, use_llm=True, config=CONFIG)
    assert state['result'] is None and applied_ai_inputs(state) == 0
    assert state['fields'] == original['fields']
    assert state['extraction']['interpreter'] == 'llm_rejected'
    assert len(calls) == 2 and '모두' in calls[-1]['validation_feedback']


@pytest.mark.parametrize('question', [
    '가동시간은 연 1000시간, 교체비는 5천만원으로 변경해줘',
    '가동시간을 연 9000시간, 평가기간은 3년으로 바꿔줘',
    '가동시간을 연 1000시간 또는 연 2000시간으로 바꿔줘',
    '설치비를 줄여줘',
    '가동시간을 현재의 두 배로 줄여줘',
])
def test_unresolved_or_invalid_requested_inputs_do_not_leave_an_old_result(question):
    original = ask(OPENING)
    state = ask(question, original)
    assert state['result'] is None and state['clarification']
    assert state['fields']['installation_krw'] == original['fields']['installation_krw']
    assert state['fields']['hours_per_year'] == original['fields']['hours_per_year']
    assert state['fields']['requested_years'] == original['fields']['requested_years']


def test_source_trace_and_lifetime_clamp_are_visible_on_first_page():
    state = ask(OPENING.replace('5년', '20년'))
    columns = build(state['result'])
    assert 'min(20, 13) = 13 년' == columns[1][0].expression
    assert any('공개 수명기간 감축' in row.label and '111.5' in row.expression for row in columns[0])
    assert any('111.5 t' == row.expression for row in columns[2])
    assert any('78,645,443원' in row.expression for row in columns[2])
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\nrender(st.session_state["saved"])', default_timeout=30)
    app.session_state['saved'] = state
    app.run()
    assert not app.exception
    content = next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert all(text in content for text in ('실제 적용값', '숫자를 대입한 식', '분석 화면 결과', 'min(20, 13)', '111.5'))


def test_recheck_first_page_retains_confirmed_values_without_stale_reduction():
    state = ask('가동시간은 연 9000시간, 평가기간은 4년으로 바꿔줘', ask(OPENING))
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\nrender(st.session_state["saved"])', default_timeout=30)
    app.session_state['saved'] = state
    app.run()
    assert not app.exception
    content = next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert all(text in content for text in ('1,000,000,000 원', '1,976 시간', '5 년', '허용 범위'))
    assert '분석 화면 결과' not in content and '42.88' not in content
