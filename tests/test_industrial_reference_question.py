from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.planning.documents import fingerprint
from portfolio_support import resources


QUESTION = '여과집진 공개자료 기준으로 총설치비 10억 원, 연 1,976시간 가동하면 5년 동안 총먼지가 얼마나 줄어?'


def ask(text, state=None):
    return respond(state, text, resources(), today='2026-11-11')


def test_public_reference_question_replays_yearly_curve_and_cost_changes():
    state = ask(QUESTION)
    original = state['result']
    assert original['kind'] == 'industry_reference'
    assert original['metrics'][1]['value'] == 78_645_443
    assert original['metrics'][-1]['value'] == pytest.approx(111.5*5/13)
    assert [r['가동후_연차'] for r in original['tables']['가동연차별 참고 감축']] == list(range(6))
    changed = ask('평가기간 2년으로 바꿔줘', state)
    assert changed['result']['metrics'][-1]['value'] == pytest.approx(111.5*2/13)
    assert changed['history'][-1]['result'] == original
    report = exports(changed['result'])
    assert '가동연차별 참고 감축' in report['html']
    assert '보고서 비용효과' in report['csv'].decode('utf-8-sig')


def test_grant_needs_capital_scope_and_report_hours_require_confirmation():
    state = ask('여과집진 공개자료로 지원금 10억 원을 주면 5년 동안 총먼지를 얼마나 줄여?')
    assert not state['result'] and '민간 자부담' in state['clarification']['prompt']
    state = ask('총설치비 10억 원', state)
    assert not state['result'] and '보고서 가정 사용' in state['clarification']['choices']
    state = ask('보고서 가정 사용', state)
    assert state['result']['metrics'][-1]['value'] == pytest.approx(111.5*5/13)
    assert any(row['basis'] == '보고서 가동 가정 사용 요청' for row in state['result']['inputs'])
    without_report_hours = ask('보고서 가정 말고', state)
    assert not without_report_hours['result'] and '가동시간' in without_report_hours['clarification']['prompt']
    assert 'hours_per_year' not in without_report_hours['fields']
    grant_revision = ask('지원금은 5억원으로 바꿔', state)
    assert not ask('2년 동안', grant_revision)['result']


def test_requested_fine_particles_and_individual_catalysts_cannot_use_other_rates():
    fine = ask(QUESTION.replace('총먼지', 'PM2.5'))['result']
    assert fine['document']['missing'] == ['PM2.5']
    assert fine['tables']['가동연차별 참고 감축'] == []
    changed = ask('총먼지 말고 PM2.5', ask(QUESTION))['result']
    assert changed['document']['missing'] == ['PM2.5'] and not changed['rows']
    state = ask('공개자료 기준 SCR 설치비와 NOx 효과가 궁금해')
    assert not state['result'] and state['clarification']['choices'] == ['촉매반응(RCO·SCR 집계)']
    state = ask(state['clarification']['choices'][0], state)
    assert 'RCO·SCR 집계' in state['result']['title']


def test_rto_curve_reaches_reported_lifetime_between_years():
    state = ask('RTO 공개자료 기준 총설치비 10억 원, 연 1,976시간, 12년 동안 THC 감축량 알려줘')
    rows = state['result']['tables']['가동연차별 참고 감축']
    assert [row['가동후_연차'] for row in rows[-4:]] == [10, 10.3, 11, 12]
    assert [row['누적참고감축_t'] for row in rows[-3:]] == [717.0]*3
    changed = ask('가동시간을 줄여줘', state)
    assert changed['result'] is None and '새 연간 가동시간' in changed['clarification']['prompt']
    assert ask('연 1,000시간', changed)['result']['metrics'][-1]['value'] == pytest.approx(717.0*1000/1976)


def test_explicit_observation_only_and_unknown_change_require_confirmation():
    observed = ask(QUESTION+' 현장 실측만 봐줘.')
    assert not observed['result'] and '전후 배출구 농도' in observed['clarification']['prompt']
    ranged = ask(QUESTION.replace('5년', '5~10년'))
    assert not ranged['result'] and '각각 하나씩' in ranged['clarification']['prompt']
    forest = ask('산림 탄소 흡수 공개자료를 볼 수 있을까?')
    assert forest['route'] != 'industry_reference'


def test_tampering_and_unrelated_new_question_remain_distinct():
    state = ask(QUESTION)
    tampered = deepcopy(state['result'])
    tampered['metrics'][-1]['value'] += 100
    tampered.pop('seal')
    tampered['seal'] = fingerprint(tampered)
    with pytest.raises(ValueError, match='재현'):
        validate_result(tampered)
    unrelated = ask('새 질문 서울 강남구 차량 운행 제한을 이틀 하면?', state)
    assert unrelated['route'] != 'industry_reference'
    assert unrelated['history'][-1]['result'] == state['result']


def test_question_opens_result_with_evidence_and_report_in_real_workspace(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (resources(), []))
    monkeypatch.setattr(ui, 'browser_profile', lambda: None)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',
                              default_timeout=30).run()
    app.chat_input(key='cw_message').set_value(QUESTION).run()
    assert not app.exception
    assert app.session_state['cw_view'] == '결과'
    assert [tab.label for tab in app.tabs][:3] == ['감축 과정', '설치 실적', '사용한 근거']
    assert len(app.get('download_button')) == 3
