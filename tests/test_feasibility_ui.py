from copy import deepcopy
from streamlit.testing.v1 import AppTest
from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.assistant.inventory_proxy_intake import CONFIRM
from clicomap.assistant.portfolio_parse import CONFIRM as GENERAL
from inventory_proxy_support import resources
from municipal_support import context


def test_conditional_feasibility_result_downloads_and_history(monkeypatch,tmp_path):
    owner=new_id();history=tmp_path/'feasibility-ui.sqlite3'
    monkeypatch.setattr(ui,'_settings',lambda:(None,False));monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *a:context());monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda path=None:HistoryStore(history) if path else HistoryStore())
    a=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    a.chat_input(key='cw_message').set_value('서울 강남구에서2026-11-01부터1년간 NOx 200kg 이상 줄이고 SOx 비증가인 정책이 가능한가요? 설치 준비는0일입니다.').run()
    next(b for b in a.button if b.label==CONFIRM).click().run()
    next(b for b in a.button if b.label==GENERAL).click().run()
    assert not a.exception and a.session_state['cw_view']=='결과'
    result=deepcopy(a.session_state['cw_state']['result']);assert result['document']['model']=='feasibility_calendar_policy_v1'
    assert result['document']['request']['lead_days']==0
    assert a.metric[0].label=='조건부 대표안 지원예약액' and len(a.get('download_button'))==3
    summary=next(node.proto.body for node in a.get('html') if 'class="cw-portfolio-outcome"' in node.proto.body)
    assert 'NOx 순감축 추정' in summary and '대표안 대수 / 후보 상한' in summary
    assert '상한 미입력' in summary
    assert any('NOx 순감축 추정 하한 (t)' in table.value.columns for table in a.dataframe)
    assert any({'입력 최소 감축량 (t)','순감축 추정 하한 (t)'}<=set(table.value.columns) for table in a.dataframe)
    assert any('PM2.5' in item.value and '증가' in item.value for item in a.warning)
    thread=a.session_state['cw_thread_id'];a.button(key='cw_new').click().run()
    a.button(key='cw_recent_'+thread).click().run();a.button(key='cw_show_result').click().run()
    assert not a.exception and a.session_state['cw_state']['result']==result
