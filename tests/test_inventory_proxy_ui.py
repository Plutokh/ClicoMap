from copy import deepcopy
from streamlit.testing.v1 import AppTest
from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.assistant.inventory_proxy_intake import CONFIRM
from clicomap.assistant.portfolio_parse import CONFIRM as GENERAL
from inventory_proxy_support import resources
from municipal_support import context

QUESTION='서울 강남구에서2026-11-01부터3년간 NOx를 최소200kg 줄이면서 SOx가 늘지 않는 최소 공공지원금을 알려줘. 설치 준비는0일이야.'


def test_separate_inventory_consent_to_results_downloads_and_restored_history(monkeypatch,tmp_path):
    owner=new_id();history=tmp_path/'proxy-ui.sqlite3'
    monkeypatch.setattr(ui,'_settings',lambda:(None,False));monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *a:context());monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda path=None:HistoryStore(history) if path else HistoryStore())
    a=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    a.chat_input(key='cw_message').set_value(QUESTION).run()
    next(b for b in a.button if b.label==CONFIRM).click().run()
    assert not a.session_state['cw_state']['result']
    next(b for b in a.button if b.label==GENERAL).click().run()
    assert not a.exception and a.session_state['cw_view']=='결과'
    result=deepcopy(a.session_state['cw_state']['result']);assert result['document']['model']=='inventory_calendar_policy_v1'
    assert len(a.get('download_button'))==3 and any('별도 동의' in item.value for item in a.info)
    assert a.metric[0].value=='6,720만원'
    thread=a.session_state['cw_thread_id'];a.button(key='cw_new').click().run()
    a.button(key='cw_recent_'+thread).click().run();a.button(key='cw_show_result').click().run()
    assert not a.exception and a.session_state['cw_state']['result']==result
    a.chat_input(key='cw_message').set_value('CAPSS 기본계수는 빼줘').run()
    assert not a.exception and not a.session_state['cw_state']['result']
    assert a.session_state['cw_state']['fields']['sox_minimum_tonnes']==0
