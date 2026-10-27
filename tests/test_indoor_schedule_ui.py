"""Question routing, explicit proxy selection, reports and stale-result guards."""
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


def open_example(app):
    app.button(key='assistant_indoor_example').click().run()
    app.button(key='iq_example').click().run()
    return app


def test_question_to_schedule_reports_missing_cost_and_stale_inputs(app):
    app.button(key='assistant_indoor_example').click().run()
    assert not app.exception
    assert app.number_input(key='iq_volume_m3').value is None
    app.button(key='iq_calculate').click().run()
    assert app.error and not app.get('download_button')
    app.button(key='iq_example').click().run()
    assert not app.exception
    app.checkbox(key='iq_confirmed').check()
    app.button(key='iq_calculate').click().run()
    assert not app.exception and not app.error
    d=app.session_state['iq_record']
    assert d['result']['hours']==8. and d['result']['occupied_hours']==4.
    assert d['result']['energy_cost_saving_krw'] is None
    assert {'iq_html','iq_csv','iq_json'}<={x.key for x in app.get('download_button')}
    app.number_input(key='iq_initial_ug_m3').set_value(45.).run()
    assert any('변경' in x.value for x in app.warning)
    assert not app.get('download_button')
    app.button(key='iq_calculate').click().run()
    assert app.session_state['iq_record']['request']['initial_ug_m3']==45.
    app.checkbox(key='iq_confirmed').uncheck().run()
    assert not app.get('download_button')


def test_public_volume_proxy_does_not_fill_ach50_cadr_or_cost(app):
    open_example(app)
    app.radio(key='iq_volume_mode').set_value('공개 실험공간을 대용').run()
    app.selectbox(key='iq_house').select('House A').run()
    app.checkbox(key='iq_confirmed').check()
    app.button(key='iq_calculate').click().run()
    assert not app.exception and not app.error
    d=app.session_state['iq_record']
    assert d['request']['volume_m3']==86.
    assert d['request']['volume_evidence']=='대용값'
    assert d['request']['initial_evidence']=='가정'
    assert d['request']['segments'][0]['base_air_h']==.5
    assert d['request']['segments'][0]['base_cadr_m3h']==300.
    assert d['request']['price_krw_kwh'] is None
    assert d['selected_house_snapshot']['natural_ach_h'] is None
    app.selectbox(key='iq_house').select('House B').run()
    assert not app.get('download_button')
    assert any('변경' in x.value for x in app.warning)


def test_switching_question_removes_indoor_result_without_road_inputs(app):
    open_example(app)
    app.checkbox(key='iq_confirmed').check()
    app.button(key='iq_calculate').click().run()
    assert app.session_state['iq_record']
    app.button(key='assistant_heating_example').click().run()
    assert not app.exception
    assert app.session_state['iq_record'] is None
    assert not {'iq_html','iq_csv','iq_json'} & {x.key for x in app.get('download_button')}
    assert app.selectbox(key='hc_hp').value is None


def test_purpose_switch_preserves_edited_schedule_and_inputs(app):
    open_example(app)
    editor='iq_editor_'+str(app.session_state['iq_editor_revision'])
    app.session_state[editor]={'edited_rows':{0:{'hours':3.5,'label':'수정한 체류 구간'}},'added_rows':[],'deleted_rows':[]}
    app.number_input(key='iq_initial_ug_m3').set_value(45.).run()
    assert app.session_state['iq_snapshot_segments'][0]['hours']==3.5
    purpose=next(x.key for x in app.radio if x.key.startswith('assistant_goal_'))
    app.radio(key=purpose).set_value('historical_review').run()
    assert not app.exception and not any(x.key=='iq_calculate' for x in app.button)
    app.radio(key=purpose).set_value('scenario').run()
    assert not app.exception
    assert app.number_input(key='iq_initial_ug_m3').value==45.
    assert app.number_input(key='iq_initial_ug_m3').proto.set_value
    app.checkbox(key='iq_confirmed').check()
    app.button(key='iq_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['iq_record']['request']['segments'][0]['label']=='수정한 체류 구간'
    assert app.session_state['iq_record']['request']['segments'][0]['hours']==3.5
