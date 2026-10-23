"""Visible source/proxy boundaries, unsupported totals, reports and question invalidation."""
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
    a.button(key='assistant_road_dust_example').click().run()
    return a


def test_source_observations_density_proxy_and_stale(app):
    assert not app.exception and app.selectbox(key='du_route').value is None
    app.button(key='du_calculate').click().run()
    assert app.error and not app.get('download_button')
    app.selectbox(key='du_route').select('all')
    app.checkbox(key='du_confirmed').check()
    app.button(key='du_calculate').click().run()
    assert not app.exception and not app.error
    x=app.session_state['du_record']['result']
    assert x['observed_collected_silt_kg']==139 and x['proxy_geometric_pm25_kg'] is None
    assert {'du_html','du_csv','du_json'}<={b.key for b in app.get('download_button')}
    app.checkbox(key='du_density').check().run()
    assert not app.get('download_button') and any('변경' in w.value for w in app.warning)
    app.button(key='du_calculate').click().run()
    x=app.session_state['du_record']['result']
    assert x['proxy_geometric_pm25_kg']==pytest.approx(9.321) and x['actual_observed_pm25_capture_kg'] is None
    app.checkbox(key='du_confirmed').uncheck().run()
    assert not app.get('download_button')


def dry(app):
    app.radio(key='du_mode').set_value('건조 포장도로 재비산 시나리오').run()
    app.button(key='du_example').click().run()
    app.checkbox(key='du_confirmed').check()
    return app


def test_nonlinear_scenario_and_outside_range_full_total_missing(app):
    dry(app).button(key='du_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['du_record']['result']['conditional_resuspended_pm10_change_kg']>0
    app.number_input(key='du_0_policy_silt_g_m2').set_value(.02).run()
    assert not app.get('download_button')
    app.button(key='du_calculate').click().run()
    x=app.session_state['du_record']['result']
    assert x['complete'] is False and x['conditional_resuspended_pm10_change_kg'] is None
    assert any('미지원' in w.value for w in app.warning)
    app.button(key='assistant_heating_example').click().run()
    assert not app.exception and app.session_state['du_record'] is None
    assert not {'du_html','du_csv','du_json'}&{b.key for b in app.get('download_button')}


def test_wet_condition_does_not_get_dry_ef_and_negative_is_preserved(app):
    dry(app)
    app.number_input(key='du_0_policy_silt_g_m2').set_value(.3)
    app.button(key='du_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['du_record']['result']['conditional_resuspended_pm10_change_kg']<0
    app.checkbox(key='du_0_dry_paved').uncheck()
    app.button(key='du_calculate').click().run()
    assert app.session_state['du_record']['result']['conditional_resuspended_pm10_change_kg'] is None
