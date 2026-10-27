"""Natural-language routing, confirmations, missing outputs and invalidation."""
import pytest
from streamlit.testing.v1 import AppTest


@pytest.fixture
def app(monkeypatch):
    from clicomap.dashboard import planning_data
    from clicomap.assistant import provider
    def missing():raise OSError('합성 지역자료 없음')
    monkeypatch.setattr(planning_data,'load_inputs',missing)
    monkeypatch.setattr(provider,'configured',lambda:False)
    return AppTest.from_string('from clicomap.dashboard.policy_assistant import render\nrender()',default_timeout=30).run()


def fill(app):
    app.selectbox(key='hc_hp').select('hp-26-5')
    app.selectbox(key='hc_boiler').select('boiler-26-20')
    app.selectbox(key='hc_condition').select('heating1')
    app.selectbox(key='hc_heat_value').select('energy2022')
    app.number_input(key='hc_heat').set_value(100000.)
    app.text_area(key='hc_scope').set_value('설명용 동일열10만kWh·출수45도 온수. 현장전용·기간은 사용자 가정.')
    app.checkbox(key='hc_confirmed').check()
    return app


def test_question_to_calculation_reports_missing_aux_and_stale(app):
    app.button(key='assistant_heating_example').click().run()
    assert not app.exception and app.selectbox(key='hc_hp').value is None
    app.button(key='hc_calculate').click().run()
    assert app.error and not app.get('download_button')
    fill(app).button(key='hc_calculate').click().run()
    assert not app.exception and not app.error
    d=app.session_state['hc_record'];assert d['result']['additional_power_kwh'] is None
    assert d['result']['heatpump_main_kwh']==pytest.approx(27855.15320334262)
    assert {'hc_html','hc_csv','hc_json'}<={b.key for b in app.get('download_button')}
    app.selectbox(key='hc_condition').select('low_temperature').run()
    assert any('변경' in w.value for w in app.warning)
    assert not app.get('download_button')
    app.button(key='hc_calculate').click().run()
    assert app.session_state['hc_record']['result']['heatpump_main_kwh']==pytest.approx(42016.80672268908)
    app.checkbox(key='hc_confirmed').uncheck().run()
    assert not app.get('download_button')


def test_signed_cost_with_explicit_aux_and_proxy_confirmation(app):
    app.button(key='assistant_heating_example').click().run();fill(app)
    for key,value in [('hc_boiler_aux',1000.),('hc_hp_aux',2000.),('hc_gas_price',1200.),('hc_electric_price',1000.)]:
        app.number_input(key=key).set_value(value)
    app.text_input(key='hc_cost_note').set_value('설명용 가상세금포함 단가·부대전력')
    app.selectbox(key='hc_grid').select('komipo25_0')
    app.button(key='hc_calculate').click().run()
    assert any('대용' in e.value for e in app.error)
    app.checkbox(key='hc_grid_ack').check()
    app.button(key='hc_calculate').click().run()
    assert not app.exception and not app.error
    x=app.session_state['hc_record']['result']
    assert x['assumed_energy_cost_saving_krw']<0 and x['assumed_net_nox_reduction_kg'] is None
    app.button(key='assistant_boiler_example').click().run()
    assert not app.exception and app.session_state['hc_record'] is None
    assert not {'hc_html','hc_csv','hc_json'} & {b.key for b in app.get('download_button')}


def test_detailed_capacity_source_flags_visible(app):
    app.button(key='assistant_heating_example').click().run();fill(app)
    app.selectbox(key='hc_hp').select('hp-26-11')
    app.selectbox(key='hc_condition').select('defrost').run()
    assert any('반올림' in w.value for w in app.warning)
    app.button(key='hc_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['hc_record']['result']['reported_test_capacity_w']==49426
    app.selectbox(key='hc_condition').select('heating1').run()
    assert any('단일값' in w.value for w in app.warning)
