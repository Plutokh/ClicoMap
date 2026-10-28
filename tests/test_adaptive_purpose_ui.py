"""Purpose priorities survive real Streamlit conversation and result transitions."""
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.dashboard import conversation_workspace as ui
from clicomap.assistant.portfolio_parse import CONFIRM
from portfolio_support import resources
from municipal_support import context


@pytest.mark.parametrize('followup,purpose,first',[
    ('','budget','예산·목표에 따른 실행 대안'),
    ('감축량만 정확히 보여줘','effects','공동 배출 변화'),
    ('이전 관측과 근거를 보여줘','evidence','질문 해석·효과 근거·가정'),
    ('왜 이 정책이 더 나아?','comparison','예산·목표에 따른 실행 대안'),
    ('NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘','target','예산·목표에 따른 실행 대안'),
])
def test_first_panel_and_downloads_follow_question_purpose(monkeypatch,followup,purpose,first):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value('서울 강남구에서3년 예산1억원으로 어떤 정책이 NOx를 가장 많이 줄일까? 버스최대3대 보일러최대60대').run()
    next(b for b in app.button if b.label==CONFIRM).click().run()
    if followup:app.chat_input(key='cw_message').set_value(followup).run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    state=app.session_state['cw_state'];assert state['fields']['view_purpose']==purpose
    headings=[m.value for m in app.markdown if m.value.startswith('<div class="cw-panel-head">')]
    assert len(headings)==5 and first in headings[0]
    assert {b.key for b in app.get('download_button') if not b.key.startswith('cw_past_')}=={'cw_html','cw_csv','cw_json'}
    if purpose=='target':
        request=state['result']['document']['request']
        assert request['mode']=='min_cost' and request['minimum_tonnes']['NOx']==.1
        assert any('기준' in d.value.columns and any(d.value['기준'].eq('0.1')) for d in app.dataframe)
