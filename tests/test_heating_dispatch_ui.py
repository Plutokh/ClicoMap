"""Question → capacity constraints → explicit backup/costs → stale reports."""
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
    a.button(key='assistant_heating_example').click().run()
    a.selectbox(key='hc_analysis_mode').select('구간별 용량·보조열원 검토').run()
    return a


def fill(app):
    app.button(key='hd_example').click().run()
    app.selectbox(key='hd_hp').select('hp-26-5')
    app.selectbox(key='hd_boiler').select('boiler-26-20')
    app.selectbox(key='hd_heat_value').select('energy2022')
    app.checkbox(key='hd_confirmed').check()
    return app


def test_empty_to_peak_shortage_reports_and_stale(app):
    assert not app.exception and app.selectbox(key='hd_hp').value is None
    assert app.number_input(key='hd_base_capacity').value is None
    app.button(key='hd_calculate').click().run()
    assert app.error and not app.get('download_button')
    fill(app).button(key='hd_calculate').click().run()
    assert not app.exception and not app.error
    d=app.session_state['hd_record']
    assert d['result']['policy_unserved_kwh']==pytest.approx(29.676)
    assert d['result']['same_service_energy_cost_saving_krw'] is None
    assert {'hd_html','hd_csv','hd_json'}<={b.key for b in app.get('download_button')}
    app.number_input(key='hd_units').set_value(2).run()
    assert not app.get('download_button') and any('변경' in w.value for w in app.warning)
    app.button(key='hd_calculate').click().run()
    assert app.session_state['hd_record']['result']['policy_unserved_kwh']==0
    app.checkbox(key='hd_confirmed').uncheck().run()
    assert not app.get('download_button')


def test_limited_backup_and_explicit_cost_full_service(app):
    fill(app)
    app.selectbox(key='hd_backup').select('gas_boiler').run()
    app.number_input(key='hd_backup_capacity').set_value(20.)
    for key,value in [('hd_base_aux',0.),('hd_policy_aux',0.),('hd_gas_price',1200.),('hd_electric_price',200.)]:
        app.number_input(key=key).set_value(value)
    app.text_input(key='hd_aux_note').set_value('설명용 부대·대기·펌프 제외0가정')
    app.text_input(key='hd_cost_note').set_value('설명용 세금포함 가상단가·기본요금 제외')
    app.button(key='hd_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['hd_record']['result']['policy_unserved_kwh']==pytest.approx(9.676)
    assert app.session_state['hd_record']['result']['same_service_energy_cost_saving_krw'] is None
    app.number_input(key='hd_backup_capacity').set_value(30.).run()
    assert not app.get('download_button')
    app.button(key='hd_calculate').click().run()
    d=app.session_state['hd_record']
    assert not app.exception and not app.error
    assert d['result']['same_full_demand_met_assuming_inputs'] is True
    assert d['result']['same_service_energy_cost_saving_krw']>0
    app.button(key='assistant_farm_example').click().run()
    assert app.session_state['hd_record'] is None
    assert not {'hd_html','hd_csv','hd_json'}&{b.key for b in app.get('download_button')}


def test_ambiguous_capacity_and_source_disagreement_visible(app):
    fill(app)
    app.selectbox(key='hd_hp').select('hp-26-11')
    app.selectbox(key='hd_1_condition_id').select('low_temperature')
    app.button(key='hd_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['hd_record']['result']['complete'] is False
    assert any('역할 미확정' in w.value for w in app.warning)
    app.selectbox(key='hd_0_condition_id').select('defrost').run()
    assert not app.get('download_button')
    app.button(key='hd_calculate').click().run()
    assert app.session_state['hd_record']['result']['complete'] is True
    assert any('반올림' in w.value for w in app.warning)
