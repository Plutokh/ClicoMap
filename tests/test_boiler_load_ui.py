"""The actual assistant route works without regional road data or an LLM key."""
import pytest
from streamlit.testing.v1 import AppTest


def button(app,label):
    return next(b for b in app.button if b.label == label)


@pytest.fixture
def app(monkeypatch):
    from clicomap.dashboard import planning_data
    from clicomap.assistant import provider
    def missing():
        raise OSError('합성 검증: 지역자료 없음')
    monkeypatch.setattr(planning_data,'load_inputs',missing)
    monkeypatch.setattr(provider,'configured',lambda:False)
    return AppTest.from_string('from clicomap.dashboard.policy_assistant import render\nrender()',default_timeout=30).run()


def filled(app):
    app.selectbox(key='bl_profile_use').select('검사사례 재현 (LB-800, 2015년)')
    app.text_input(key='bl_site_note').set_value('2015년 LB-800 검사사례 재현 가정')
    app.number_input(key='bl_reference_hours').set_value(8.)
    app.number_input(key='bl_period_hours').set_value(24.)
    app.number_input(key='bl_eta_ref').set_value(90.)
    app.number_input(key='bl_eta_alt').set_value(90.)
    app.number_input(key='bl_lhv').set_value(38.5)
    app.text_input(key='bl_efficiency_note').set_value('설명용 동일 효율90% 가정')
    app.text_input(key='bl_lhv_note').set_value('같은 LNG·체적상태38.5 가정, 검사 원문 기준 미확보')
    app.checkbox(key='bl_confirmed').check()
    return app


def test_question_conditions_conservation_reports_and_invalidation(app):
    app.button(key='assistant_boiler_example').click().run()
    assert not app.exception
    assert app.number_input(key='bl_reference_load').value == 91.6
    assert app.number_input(key='bl_alternative_load').value == 61.2
    assert app.selectbox(key='bl_profile_use').value is None
    app.button(key='bl_calculate').click().run()
    assert app.error and not app.get('download_button')
    filled(app).button(key='bl_calculate').click().run()
    assert not app.exception and not app.error
    assert app.session_state['bl_record']['savings']['fuel_nm3'] == 0
    assert {'bl_html','bl_csv','bl_json'} <= {b.key for b in app.get('download_button')}
    app.number_input(key='bl_eta_alt').set_value(85.).run()
    assert app.warning
    assert not {'bl_html','bl_csv','bl_json'} & {b.key for b in app.get('download_button')}
    app.button(key='bl_calculate').click().run()
    assert app.session_state['bl_record']['savings']['fuel_nm3'] < 0
    app.checkbox(key='bl_confirmed').uncheck().run()
    assert not app.get('download_button')


def test_new_question_reset_and_extrapolation_rejection(app):
    app.button(key='assistant_boiler_example').click().run()
    filled(app).button(key='bl_calculate').click().run()
    app.text_area(key='assistant_question_text').set_value('보일러 부하를 70.4%에서 50%로 바꾸면?')
    button(app,'질문 해석하기').click().run()
    assert not app.exception
    assert app.session_state['bl_record'] is None
    assert app.number_input(key='bl_reference_load').value == 70.4
    assert app.number_input(key='bl_alternative_load').value == 50.
    assert app.selectbox(key='bl_profile_use').value is None
    app.selectbox(key='bl_profile_use').select('다른 현장의 대용 자료로 검토')
    app.text_input(key='bl_site_note').set_value('다른 보일러 대용 가정')
    app.number_input(key='bl_reference_hours').set_value(8.)
    app.number_input(key='bl_period_hours').set_value(24.)
    app.checkbox(key='bl_confirmed').check()
    app.button(key='bl_calculate').click().run()
    assert any('외삽' in e.value for e in app.error)
    assert not app.get('download_button')


def test_vehicle_route_still_requires_regional_inventory(app):
    app.button(key='assistant_example').click().run()
    assert not app.exception
    assert any('지역자료 없음' in m.value for m in app.info)
    assert not any(b.label=='이 조건으로 계산하기' for b in app.button)
