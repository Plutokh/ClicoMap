"""Real chat/result/reopen/branch journeys, without an external AI request."""
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.proto.RootContainer_pb2 import RootContainer

from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.assistant.portfolio_parse import CONFIRM
from portfolio_support import resources
from municipal_support import context

QUESTION='서울 강남구에서3년 예산1억원으로 NOx를 가장 많이 줄여줘. 버스최대3대 보일러최대60대'


@pytest.fixture
def setup(monkeypatch,tmp_path):
    owner=new_id();path=tmp_path/'history.sqlite3'
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda location=None:HistoryStore(path) if location else HistoryStore())
    return owner,path


def app():
    return AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()


def submit(a,text):
    a.chat_input(key='cw_message').set_value(text).run()
    assert not a.exception


def ready(a):
    submit(a,QUESTION)
    next(b for b in a.button if b.label==CONFIRM).click().run()
    assert not a.exception and a.session_state['cw_state']['result']


def test_new_chat_reopens_full_conversation_review_and_preserves_credentials(setup):
    a=app();a.session_state['llm_api_key']='synthetic-only';ready(a)
    thread=a.session_state['cw_thread_id'];state=deepcopy(a.session_state['cw_state'])
    reviews=deepcopy(a.session_state['cw_reviews'])
    a.button(key='cw_new').click().run()
    assert not a.exception and not a.session_state['cw_state']['messages']
    assert a.session_state['llm_api_key']=='synthetic-only'
    assert len(a.session_state['cw_history_store'].threads(setup[0]))==1
    a.button(key='cw_recent_'+thread).click().run()
    assert not a.exception and a.session_state['cw_state']==state
    assert a.session_state['cw_reviews']==reviews and a.session_state['cw_view']=='대화'
    a.button(key='cw_show_result').click().run()
    assert not a.exception and {d.key for d in a.get('download_button')}=={'cw_html','cw_csv','cw_json'}


def test_new_browser_session_can_reopen_analysis_and_branch_without_overwriting_latest(setup):
    owner,path=setup;a=app();ready(a)
    original_thread=a.session_state['cw_thread_id'];old=deepcopy(a.session_state['cw_state']['result'])
    old_analysis=HistoryStore(path).analyses(owner)[0]['id']
    submit(a,'예산5천만원');latest=deepcopy(a.session_state['cw_state']['result'])
    b=app();assert not b.exception and not b.session_state['cw_state']['messages']
    b.selectbox(key='cw_analysis_choice').set_value(old_analysis).run()
    b.button(key='cw_load_analysis').click().run()
    assert not b.exception and b.session_state['cw_view']=='결과'
    assert b.session_state['cw_open_analysis']['state']['result']==old
    assert any('과거 분석 기록' in x.value for x in b.info)
    submit(b,'단일 정책만')
    assert b.session_state['cw_thread_id']!=original_thread
    assert b.session_state['cw_state']['fields']['budget_million']==100
    assert HistoryStore(path).load(owner,original_thread)['state']['result']==latest
    assert len(HistoryStore(path).threads(owner))==2


def test_owner_isolation_in_actual_history_widgets(setup,monkeypatch):
    a=app();ready(a)
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=new_id(),persistent=True))
    b=app()
    assert not b.exception and not any(x.key=='cw_load_thread' for x in b.button)
    assert not any(x.key=='cw_load_analysis' for x in b.button)


def test_code_reload_reopens_store_without_stale_methods_or_record_loss(setup):
    class PreviousStore(HistoryStore):
        def threads(self,owner,query=''):
            return super().threads(owner,query)
    a=app();ready(a);thread=a.session_state['cw_thread_id']
    original=deepcopy(a.session_state['cw_state']['result'])
    a.session_state['cw_history_store']=PreviousStore(setup[1])
    a.run()
    assert not a.exception
    assert a.session_state['cw_history_store'].threads(setup[0],'',0)[0]['id']==thread
    assert a.session_state['cw_state']['result']==original


def test_recommendations_are_policy_decisions_and_audit_follows_chat_controls(setup,monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(ui,'_settings',lambda:(object(),True))
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs:dict(route='portfolio',updates=[]))
    a=app()
    from clicomap.dashboard.policy_workbench import EXAMPLES

    assert all('나라호' not in title+question and '실내' not in title+question for group in EXAMPLES.values() for title,question in group)
    submit(a,'NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘')
    assert a.session_state['cw_state']['fields']['nox_minimum_tonnes']==.1
    main=list(a.main)
    audit=next(x for x in a.expander if x.label=='해석된 조건과 원문 보기')
    choices=[x for x in a.button if (x.key or '').startswith('cw_choice_')]
    assert choices and all(main.index(x)<main.index(audit) for x in choices)
    bottom=a._tree.children[RootContainer.BOTTOM]
    assert a.chat_input[0] in list(bottom)
    submit(a,'안녕하세요')
    choices=a.session_state['cw_state']['clarification']['choices']
    assert choices and all('나라호' not in x for x in choices)
