"""Explicit source/year and material units with invalidation of downloadable results."""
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
    a.button(key='assistant_voc_example').click().run();return a


def test_source_selection_recalculation_support_and_stale(app):
    assert not app.exception and app.selectbox(key='vl_record_id').value is None
    app.button(key='vl_calculate').click().run();assert app.error and not app.get('download_button')
    app.selectbox(key='vl_record_id').select('auto-2023');app.checkbox(key='vl_confirmed').check()
    app.button(key='vl_calculate').click().run();assert not app.exception and not app.error
    x=app.session_state['vl_record']['result']
    assert x['reported_change_kg_per_year']==6946 and x['recalculated_change_kg_per_year']!=6946
    assert x['reported_program_support_krw']==276000000 and x['actual_installation_paid_krw'] is None
    assert {'vl_html','vl_csv','vl_json'}<={b.key for b in app.get('download_button')}
    app.selectbox(key='vl_record_id').select('laundry-2024').run()
    assert not app.get('download_button') and any('변경' in w.value for w in app.warning)
    app.button(key='vl_calculate').click().run();assert app.session_state['vl_record']['result']['year']==2024
    app.checkbox(key='vl_confirmed').uncheck().run();assert not app.get('download_button')


def material(app):
    app.radio(key='vl_mode').set_value('용제 함유·공기방출 시나리오').run()
    app.button(key='vl_example').click().run();app.checkbox(key='vl_confirmed').check();return app


def test_material_content_and_release_distinct_and_unit_change_does_not_reuse_values(app):
    material(app).button(key='vl_calculate').click().run()
    assert not app.exception and not app.error
    x=app.session_state['vl_record']['result']
    assert x['conditional_contained_voc_change_kg']==20 and x['conditional_air_voc_change_kg']==7
    app.selectbox(key='vl_0_policy_basis').select('mass').run()
    assert not app.exception and not app.get('download_button')
    assert app.number_input(key='vl_0_policy_quantity_mass').value is None
    assert app.number_input(key='vl_0_policy_content_mass').value is None
    app.number_input(key='vl_0_policy_quantity_mass').set_value(100.)
    app.number_input(key='vl_0_policy_content_mass').set_value(10.)
    app.button(key='vl_calculate').click().run()
    assert not app.exception and not app.error and app.session_state['vl_record']['result']['conditional_air_voc_change_kg']==7


def test_missing_release_not_zero_and_question_switch_invalidates(app):
    material(app);app.number_input(key='vl_0_policy_airborne_pct').set_value(None)
    app.button(key='vl_calculate').click().run();assert not app.exception and not app.error
    x=app.session_state['vl_record']['result']
    assert x['policy_contained_voc_kg']==10 and x['conditional_air_voc_change_kg'] is None
    assert x['known_air_voc_change_subtotal_kg'] is None
    assert any('미산출' in w.value for w in app.warning)
    app.button(key='assistant_cooking_example').click().run()
    assert not app.exception and app.session_state['vl_record'] is None
    assert not {'vl_html','vl_csv','vl_json'}&{b.key for b in app.get('download_button')}
