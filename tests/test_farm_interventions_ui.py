"""Actual evidence selection, gated transfers, report staleness and route isolation."""
import pytest
from streamlit.testing.v1 import AppTest


@pytest.fixture
def app(monkeypatch):
    from clicomap.dashboard import planning_data
    from clicomap.assistant import provider
    def missing():
        raise OSError('합성 지역자료 없음')
    monkeypatch.setattr(planning_data,'load_inputs',missing)
    monkeypatch.setattr(provider,'configured',lambda:False)
    a=AppTest.from_string('from clicomap.dashboard.policy_assistant import render\nrender()',default_timeout=30).run()
    a.button(key='assistant_farm_example').click().run()
    a.radio(key='ff_mode').set_value('액비순환 실증 조건 검토').run()
    return a


def test_reference_review_then_changed_case_invalidates_reports(app):
    assert not app.exception and app.selectbox(key='fi_case').value is None
    app.button(key='fi_calculate').click().run()
    assert app.error and not app.get('download_button')
    app.selectbox(key='fi_case').select('summer-daily')
    app.checkbox(key='fi_confirmed').check()
    app.button(key='fi_calculate').click().run()
    assert not app.exception and not app.error
    d=app.session_state['fi_record']
    assert d['result']['difference_g_head_h']<0 and d['result']['difference_transfer_kg'] is None
    assert {'fi_html','fi_csv','fi_json'}<={x.key for x in app.get('download_button')}
    app.selectbox(key='fi_case').select('fall-daily').run()
    assert not app.get('download_button') and any('다시 검토' in x.value for x in app.warning)


def test_transfer_outside_season_remains_missing_then_same_season_is_assumption(app):
    app.selectbox(key='fi_case').select('summer-daily')
    app.checkbox(key='fi_transfer').check().run()
    app.number_input(key='fi_heads').set_value(240)
    app.number_input(key='fi_hours').set_value(336.)
    app.selectbox(key='fi_season').select('winter')
    app.text_area(key='fi_note').set_value('설명용 전용조건;실제 효과 아님')
    app.checkbox(key='fi_confirmed').check()
    app.button(key='fi_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['fi_record']['result']['difference_transfer_kg'] is None
    assert any('계절' in x.value for x in app.warning)
    app.selectbox(key='fi_season').select('summer').run()
    assert not app.get('download_button')
    app.button(key='fi_calculate').click().run()
    assert app.session_state['fi_record']['result']['difference_transfer_kg']==pytest.approx(-26.208)
    assert app.session_state['fi_record']['result']['actual_installation_paid_krw'] is None
    app.checkbox(key='fi_confirmed').uncheck().run()
    assert not app.get('download_button')


def test_bin_gap_and_switching_question_do_not_leak_reports(app):
    app.selectbox(key='fi_case').select('fall-q50-55')
    app.checkbox(key='fi_transfer').check().run()
    app.number_input(key='fi_heads').set_value(100)
    app.number_input(key='fi_hours').set_value(2.)
    app.selectbox(key='fi_season').select('autumn')
    app.number_input(key='fi_flow').set_value(30.)
    app.text_area(key='fi_note').set_value('가정 조건이며 범위 밖이면 미산출')
    app.checkbox(key='fi_confirmed').check()
    app.button(key='fi_calculate').click().run()
    assert not app.exception and app.session_state['fi_record']['result']['difference_transfer_kg'] is None
    app.number_input(key='fi_flow').set_value(52.).run()
    app.button(key='fi_calculate').click().run()
    assert app.session_state['fi_record']['result']['difference_transfer_kg']==pytest.approx(.072)
    app.button(key='assistant_heating_example').click().run()
    assert not app.exception and app.session_state['fi_record'] is None
    assert not {'fi_html','fi_csv','fi_json'}&{x.key for x in app.get('download_button')}
