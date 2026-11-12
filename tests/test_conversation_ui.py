import pytest
from streamlit.testing.v1 import AppTest
from streamlit.proto.RootContainer_pb2 import RootContainer
from clicomap.dashboard import conversation_workspace as ui


@pytest.fixture
def app(monkeypatch):
    # Source-backed public record avoids synthetic UI-only arithmetic.
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    return AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=45).run()


def submit(a,text):return a.chat_input(key='cw_message').set_value(text).run()


def test_welcome_chat_auto_results_conditions_and_downloads(app):
    assert not app.exception and len(app.chat_input)==1
    assert any('검토할 정책을 알려주세요' in element.proto.body for element in app.get('html'))
    assert app.chat_input[0] in list(app._tree.children[RootContainer.MAIN])
    submit(app,'나라호 2023년 공개 기록의 전력당 보고 요금은?')
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.chat_input[0] in list(app._tree.children[RootContainer.BOTTOM])
    result=app.session_state['cw_state']['result'];assert result['kind']=='shore'
    assert len(app.get('download_button'))==3
    app.button(key='cw_to_conditions').click().run()
    assert not app.exception and app.session_state['cw_view']=='조건·근거'
    assert any('이번 계산' in h.value for h in app.subheader)


def test_invalid_followup_removes_current_download_and_shows_reconfirmation(app):
    submit(app,'나라호 2023년 육상전력 기록을 알려줘')
    submit(app,'나라호 2030년으로 바꿔줘')
    assert not app.exception and app.session_state['cw_view']=='대화'
    assert app.session_state['cw_state']['result'] is None
    # Prior frozen download is labelled history, never presented as the current result.
    assert all(item.key.startswith('cw_past_') for item in app.get('download_button'))
    assert app.session_state['cw_state']['clarification']


def test_new_conversation_clears_context_and_preserves_session_credentials(app):
    app.session_state['llm_api_key']='synthetic-session-only'
    submit(app,'나라호 2023년 공개 기록 보기')
    app.button(key='cw_new').click().run()
    assert not app.exception and app.session_state['cw_state']['messages']==[]
    assert app.session_state['llm_api_key']=='synthetic-session-only'
    assert not app.get('download_button')


def test_public_app_entry_is_conversation_not_an_empty_planning_form():
    a=AppTest.from_string('from clicomap.app import main\nmain()',default_timeout=90).run()
    assert not a.exception and a.session_state['view_mode']=='Assistant'
    assert not any(r.key=='view_mode' for r in a.radio)
    assert len(a.chat_input)==1 and not any(getattr(x,'key',None)=='pw_mode' for x in a.radio)
    a.session_state['view_mode']='Historical'
    a.run()
    assert a.session_state['view_mode']=='Assistant' and len(a.chat_input)==1
