from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.data_access.voc import load_voc
from clicomap.assistant.shore_intake import CONFIRM
from shore_conversation_support import QUESTION,resources


@pytest.fixture
def app(monkeypatch,tmp_path):
    r=resources();r['voc']=load_voc();owner=new_id()
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(r,[]))
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda *a:HistoryStore(tmp_path/'history.sqlite3'))
    return AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=45).run()


def send(a,text):
    a.chat_input(key='cw_message').set_value(text).run()
    assert not a.exception


def test_shore_cost_then_target_purpose_switch_exports_and_frozen_history(app):
    send(app,QUESTION.replace('연료1500원/L','연료0원/L'))
    next(b for b in app.button if b.label==CONFIRM).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.tabs[0].label=='운전 에너지비'
    assert any('비 증가' in c.value for c in app.caption)
    assert app.get('plotly_chart') and len(app.get('download_button'))==3
    old=deepcopy(app.session_state['cw_state']['result'])
    send(app,'NOx도 증가하면 안 돼. 소비단 전력 NOx계수0.02kg/kWh')
    assert app.tabs[0].label=='NOx 목표 판정'
    assert any(m.label=='NOx 순대체량' for m in app.metric)
    assert any('목표 미충족' in c.value for c in app.caption)
    assert app.session_state['cw_state']['history'][-1]['result']==old
    app.button(key='cw_to_conditions').click().run()
    assert not app.exception and app.session_state['cw_view']=='조건·근거'


def test_voc_keeps_partial_status_and_independent_usage_followup(app):
    send(app,'VOC 용제 기준 사용량1000L 대안 사용량1200L 기존 함유량500g/L 대안 함유량200g/L')
    assert app.tabs[0].label=='물질수지'
    assert any(m.value=='공기배출분율 필요' for m in app.metric)
    assert len(app.get('download_button'))==3
    send(app,'양쪽 공기배출분율80%')
    assert app.session_state['cw_state']['result']['document']['result']['conditional_air_voc_change_kg']==208
    send(app,'대안 사용량1500L로 바꿔줘')
    assert app.session_state['cw_state']['result']['document']['result']['conditional_air_voc_change_kg']==160
    send(app,'VOC 최소200kg 감축')
    assert app.tabs[0].label=='VOC 목표 판정' and any('목표 미충족' in c.value for c in app.caption)
    assert app.button(key='cw_to_chat') and app.button(key='cw_to_conditions')
