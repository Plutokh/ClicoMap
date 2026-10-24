"""Public actual inputs, explicit assumptions, incomplete data and stale reports."""
import pytest
from streamlit.testing.v1 import AppTest


@pytest.fixture
def app(monkeypatch):
    from clicomap.dashboard import planning_data
    from clicomap.assistant import provider
    def missing():
        raise OSError('합성 지역자료 없음')
    monkeypatch.setattr(planning_data, 'load_inputs', missing)
    monkeypatch.setattr(provider, 'configured', lambda:False)
    return AppTest.from_string('from clicomap.dashboard.policy_assistant import render\nrender()',default_timeout=30).run()


def test_public_visit_question_to_reports_and_changed_basis_stales(app):
    app.button(key='assistant_farm_example').click().run()
    assert not app.exception
    assert app.selectbox(key='ff_observation_piglet').value is None
    app.button(key='ff_calculate').click().run()
    assert app.error and not app.get('download_button')
    app.selectbox(key='ff_observation_piglet').select('piglet-2020-05-21')
    app.selectbox(key='ff_basis').select('indoor')
    app.checkbox(key='ff_confirmed').check()
    app.button(key='ff_calculate').click().run()
    assert not app.exception and not app.error
    doc = app.session_state['ff_record']
    assert doc['reference_snapshot']['ventilation_m3_h']==3394.
    assert doc['result']['period_mass_kg'] is None
    assert {'ff_html','ff_csv','ff_json'} <= {x.key for x in app.get('download_button')}
    app.selectbox(key='ff_basis').select('outdoor').run()
    assert any('변경' in x.value for x in app.warning)
    assert not app.get('download_button')
    app.button(key='ff_calculate').click().run()
    app.checkbox(key='ff_confirmed').uncheck().run()
    assert not app.get('download_button')


def test_conditional_comparison_missing_cost_and_reconfirmed_report(app):
    app.button(key='assistant_farm_example').click().run()
    app.radio(key='ff_mode').set_value('같은 기간의 조건 비교').run()
    app.button(key='ff_example').click().run()
    app.checkbox(key='ff_confirmed').check()
    app.button(key='ff_calculate').click().run()
    assert not app.exception and not app.error
    doc=app.session_state['ff_record']
    assert doc['result']['difference_kg']<0
    assert doc['result']['scenario_cost_saving_krw'] is None
    app.number_input(key='ff_base_cost').set_value(50.)
    app.number_input(key='ff_policy_cost').set_value(100.)
    app.text_area(key='ff_cost_note').set_value('동일기간 사료·전력 설명가정').run()
    assert not app.get('download_button')
    app.button(key='ff_calculate').click().run()
    assert app.session_state['ff_record']['result']['scenario_cost_saving_krw']==-50.
    assert app.get('download_button')


def test_missing_public_pm_and_switch_question_keep_original_routes(app):
    app.button(key='assistant_farm_example').click().run()
    app.selectbox(key='ff_observation_piglet').select('piglet-2020-06-05')
    app.selectbox(key='ff_pollutant').select('PM10')
    app.checkbox(key='ff_confirmed').check()
    app.button(key='ff_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['ff_record']['result']['kg_h'] is None
    assert app.get('download_button')
    app.button(key='assistant_indoor_example').click().run()
    assert not app.exception and app.session_state['ff_record'] is None
    assert app.number_input(key='iq_volume_m3').value is None
    assert not {'ff_html','ff_csv','ff_json'} & {x.key for x in app.get('download_button')}


def test_purpose_switch_preserves_edited_flux_rows_and_cost(app):
    app.button(key='assistant_farm_example').click().run()
    app.radio(key='ff_mode').set_value('같은 기간의 조건 비교').run()
    app.button(key='ff_example').click().run()
    editor='ff_editor_'+str(app.session_state['ff_revision'])
    app.session_state[editor]={'edited_rows':{0:{'label':'수정한 배출 구간'}},'added_rows':[],'deleted_rows':[]}
    app.number_input(key='ff_base_cost').set_value(57.).run()
    assert app.session_state['ff_snapshot_rows'][0]['label']=='수정한 배출 구간'
    purpose=next(x.key for x in app.radio if x.key.startswith('assistant_goal_'))
    app.radio(key=purpose).set_value('historical_review').run()
    assert not app.exception and not any(x.key=='ff_calculate' for x in app.button)
    app.radio(key=purpose).set_value('scenario').run()
    assert not app.exception and app.number_input(key='ff_base_cost').value==57.
    assert app.number_input(key='ff_base_cost').proto.set_value
    app.checkbox(key='ff_confirmed').check()
    app.button(key='ff_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['ff_record']['request']['rows'][0]['label']=='수정한 배출 구간'
