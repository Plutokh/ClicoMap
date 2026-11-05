from streamlit.testing.v1 import AppTest
from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.assistant.portfolio_parse import CONFIRM
from inventory_proxy_support import resources
from municipal_support import context


def test_explanation_survives_new_conversation_and_mixed_request_keeps_calculation(monkeypatch,tmp_path):
    owner=new_id();history=tmp_path/'explanation-ui.sqlite3'
    monkeypatch.setattr(ui,'_settings',lambda:(None,False));monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *a:context());monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda path=None:HistoryStore(history) if path else HistoryStore())
    a=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    question='NOx와 암모니아를 줄인 양을 PM2.5 감축량으로 그냥 합쳐도 되나요?'
    a.chat_input(key='cw_message').set_value(question).run()
    assert not a.exception and a.session_state['cw_view']=='대화'
    assert a.session_state['cw_state']['explanation']['card']=='precursor_conversion'
    assert any('국가미세먼지정보센터' in x.value for x in a.markdown)
    thread=a.session_state['cw_thread_id'];a.button(key='cw_new').click().run()
    a.button(key='cw_recent_'+thread).click().run()
    assert not a.exception and a.session_state['cw_state']['explanation']['card']=='precursor_conversion'
    assert any(question in x.value for x in a.markdown)
    a.button(key='cw_new').click().run()
    mixed='서울 강남구 1년 예산 5천만원으로 NOx를 최대한 줄여줘. NOx 감축을 PM2.5 감축량에 그대로 합산해도 돼?'
    a.chat_input(key='cw_message').set_value(mixed).run()
    state=a.session_state['cw_state']
    assert state['fields']['budget_million']==50 and state['fields']['portfolio_goal']=='NOx'
    assert state['explanation']['numeric_request_preserved'] and not state['result']
    next(b for b in a.button if b.label==CONFIRM).click().run()
    assert not a.exception and a.session_state['cw_view']=='결과'
    assert a.session_state['cw_state']['result']['document']['request']['budget_krw']==50_000_000
