from streamlit.testing.v1 import AppTest
from clicomap.assistant import provider


def test_session_settings_no_auto_network_password_probe_and_clear(monkeypatch,tmp_path):
    monkeypatch.setattr(provider,'LOCAL_CONFIG_PATH',tmp_path/'assistant.local.json')
    for name in ('GROQ_API_KEY','XAI_API_KEY','OPENAI_API_KEY','CLICOMAP_ASSISTANT_BASE_URL','CLICOMAP_ASSISTANT_MODEL','CLICOMAP_ASSISTANT_PROTOCOL'):
        monkeypatch.delenv(name,raising=False)
    calls=[]
    monkeypatch.setattr(provider,'probe',lambda config:calls.append((config.model,config.api_key)) or True)
    app=AppTest.from_string('from clicomap.dashboard.llm_settings import render\nrender()',default_timeout=30).run()
    assert not calls and app.button(key='llm_probe').disabled
    app.text_input(key='llm_api_key').set_value('session-test-secret').run()
    assert not calls and not app.exception
    assert app.text_input(key='llm_api_key').proto.type==1
    app.button(key='llm_probe').click().run()
    assert calls==[(provider.DEFAULT_MODEL,'session-test-secret')]
    assert all('session-test-secret' not in x.value for x in app.success)
    app.button(key='llm_clear_key').click().run()
    assert app.text_input(key='llm_api_key').value=='' and app.button(key='llm_probe').disabled


def test_save_once_then_new_session_automatically_loads_and_can_remove(tmp_path,monkeypatch):
    monkeypatch.setattr(provider,'LOCAL_CONFIG_PATH',tmp_path/'assistant.local.json')
    for name in ('GROQ_API_KEY','XAI_API_KEY','OPENAI_API_KEY','CLICOMAP_ASSISTANT_BASE_URL','CLICOMAP_ASSISTANT_MODEL','CLICOMAP_ASSISTANT_PROTOCOL'):
        monkeypatch.delenv(name,raising=False)
    app=AppTest.from_string('from clicomap.dashboard.llm_settings import render\nrender()',default_timeout=30).run()
    app.text_input(key='llm_api_key').set_value('synthetic-local-secret').run()
    app.button(key='llm_save_local').click().run()
    assert not app.exception and app.radio(key='llm_source').value=='자동 연결'
    assert provider.local_connection().api_key=='synthetic-local-secret'
    assert all('synthetic-local-secret' not in item.value for item in app.caption)
    fresh=AppTest.from_string('from clicomap.dashboard.llm_settings import render\nrender()',default_timeout=30).run()
    assert not fresh.exception and fresh.radio(key='llm_source').value=='자동 연결'
    assert not fresh.button(key='llm_probe').disabled
    assert not fresh.text_input
    fresh.button(key='llm_delete_local').click().run()
    assert not fresh.exception and not provider.LOCAL_CONFIG_PATH.exists()
    assert fresh.radio(key='llm_source').value=='직접 설정'


def test_environment_takes_precedence_and_bad_local_config_is_safe(tmp_path,monkeypatch):
    monkeypatch.setattr(provider,'LOCAL_CONFIG_PATH',tmp_path/'assistant.local.json')
    monkeypatch.setenv('OPENAI_API_KEY','synthetic-environment-secret')
    monkeypatch.setenv('CLICOMAP_ASSISTANT_MODEL','synthetic-model')
    monkeypatch.setenv('CLICOMAP_ASSISTANT_BASE_URL','https://example.org/v1')
    provider.save_local_connection(provider.connection('https://example.net/v1','local-model','synthetic-local-secret'))
    assert provider.default_connection().api_key=='synthetic-environment-secret'
    monkeypatch.delenv('OPENAI_API_KEY')
    provider.LOCAL_CONFIG_PATH.write_text('{invalid',encoding='utf-8')
    assert provider.default_connection() is None


def test_saved_connection_enables_ai_in_fresh_workspace(tmp_path,monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui
    from portfolio_support import resources

    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setenv('CLICOMAP_OUTPUT_ROOT',str(tmp_path))
    monkeypatch.setattr(provider,'LOCAL_CONFIG_PATH',tmp_path/'assistant.local.json')
    for name in ('GROQ_API_KEY','XAI_API_KEY','OPENAI_API_KEY','CLICOMAP_ASSISTANT_BASE_URL','CLICOMAP_ASSISTANT_MODEL','CLICOMAP_ASSISTANT_PROTOCOL'):
        monkeypatch.delenv(name,raising=False)
    provider.save_local_connection(provider.connection('https://example.org/v1','test-model','synthetic-secret'))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=30).run()
    assert not app.exception and app.toggle(key='cw_use_ai').value
    assert not app.toggle(key='cw_use_ai').disabled
    assert app.session_state['assistant_llm_connection'].model=='test-model'
    assert app.button(key='cw_new').label=='새 대화'
    assert any(panel.label=='설정과 연구 도구' for panel in app.expander)
    app.toggle(key='cw_use_ai').set_value(False).run()
    app.run()
    assert not app.exception
    assert not app.toggle(key='cw_use_ai').value
    assert app.session_state['assistant_llm_connection'].model=='test-model'
