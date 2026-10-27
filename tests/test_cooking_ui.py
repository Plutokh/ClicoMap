"""Source/assumption boundaries and downloadable snapshot invalidation."""
import pytest
from streamlit.testing.v1 import AppTest


@pytest.fixture
def app(monkeypatch):
    from clicomap.dashboard import planning_data
    from clicomap.assistant import provider
    def missing():raise OSError('합성 지역자료 없음')
    monkeypatch.setattr(planning_data,'load_inputs',missing)
    monkeypatch.setattr(provider,'configured',lambda:False)
    a=AppTest.from_string('from clicomap.dashboard.policy_assistant import render\nrender()',default_timeout=30).run()
    a.button(key='assistant_cooking_example').click().run();return a


def test_observation_explicit_selection_and_stale(app):
    assert not app.exception and app.selectbox(key='ck_pollutant').value is None and app.selectbox(key='ck_site').value is None
    app.button(key='ck_calculate').click().run()
    assert app.error and not app.get('download_button')
    app.selectbox(key='ck_pollutant').select('PM25');app.selectbox(key='ck_site').select('all')
    app.checkbox(key='ck_confirmed').check();app.button(key='ck_calculate').click().run()
    assert not app.exception and not app.error
    x=app.session_state['ck_record']['result']
    assert x['selected_pairs']==10 and x['actual_observed_mass_removed_kg'] is None
    assert {'ck_html','ck_csv','ck_json'}<={b.key for b in app.get('download_button')}
    app.selectbox(key='ck_site').select('E').run()
    assert not app.get('download_button') and any('변경' in w.value for w in app.warning)
    app.button(key='ck_calculate').click().run();assert app.session_state['ck_record']['result']['selected_pairs']==2
    app.checkbox(key='ck_confirmed').uncheck().run();assert not app.get('download_button')


def balance(app):
    app.radio(key='ck_mode').set_value('후드·덕트·장치 물질수지 시나리오').run()
    app.button(key='ck_example').click().run();app.checkbox(key='ck_confirmed').check();return app


def test_balance_and_explicit_transfer_without_automatic_capture(app):
    balance(app).button(key='ck_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['ck_record']['result']['conditional_untreated_pathway_change_kg']==pytest.approx(.27)
    app.selectbox(key='ck_0_policy_source_PM25').select('E-2-PM25').run()
    assert not app.get('download_button')
    app.button(key='ck_calculate').click().run();assert app.error and app.session_state['ck_record'] is None
    app.checkbox(key='ck_transfer').check();app.button(key='ck_calculate').click().run()
    assert not app.exception and not app.error
    doc=app.session_state['ck_record']
    assert doc['rows'][0]['policy']['input_resolved']['capture_pct']==80
    assert doc['rows'][0]['policy']['input_resolved']['device_efficiency_pct']==24.4
    assert doc['result']['conditional_untreated_pathway_change_kg']<0
    app.selectbox(key='ck_pollutant').select('PM10').run();assert not app.get('download_button')


def test_missing_not_zero_and_question_switch_invalidates(app):
    balance(app);app.number_input(key='ck_0_policy_capture_pct').set_value(None)
    app.button(key='ck_calculate').click().run()
    assert not app.exception and not app.error
    x=app.session_state['ck_record']['result']
    assert not x['complete'] and x['conditional_untreated_pathway_change_kg'] is None
    assert x['known_untreated_change_subtotal_kg'] is None
    assert any('미산출' in w.value for w in app.warning)
    app.button(key='assistant_road_dust_example').click().run()
    assert not app.exception and app.session_state['ck_record'] is None
    assert not {'ck_html','ck_csv','ck_json'}&{b.key for b in app.get('download_button')}
