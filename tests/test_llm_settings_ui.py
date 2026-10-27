from streamlit.testing.v1 import AppTest
from clicomap.assistant import provider


def test_session_settings_no_auto_network_password_probe_and_clear(monkeypatch):
    calls=[]
    monkeypatch.setattr(provider,'probe',lambda config:calls.append((config.model,config.api_key)) or True)
    app=AppTest.from_string('from clicomap.dashboard.llm_settings import render\nrender()',default_timeout=30).run()
    assert not calls and app.button(key='llm_probe').disabled
    app.text_input(key='llm_api_key').set_value('session-test-secret').run()
    assert not calls and not app.exception
    assert app.text_input(key='llm_api_key').proto.type==1
    app.button(key='llm_probe').click().run()
    assert calls==[(provider.CAMPUS_MODEL,'session-test-secret')]
    assert all('session-test-secret' not in x.value for x in app.success)
    app.button(key='llm_clear_key').click().run()
    assert app.text_input(key='llm_api_key').value=='' and app.button(key='llm_probe').disabled
