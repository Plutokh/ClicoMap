from streamlit.testing.v1 import AppTest

from clicomap.assistant.pathway_edits import PUBLIC
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from fiscal_support import resources
from municipal_support import context


def test_financing_is_visible_and_calculation_waits_for_confirmation(monkeypatch,tmp_path):
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_policy_context',lambda *a:context())
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=new_id(),persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda *a:HistoryStore(tmp_path/'history.sqlite3'))
    question='서울 강남구에서 2027년1월부터 보일러 지원을3년간 첫해5천만원, 둘째해0원, 셋째해0원으로 해줘. 국비3천만원과 구비2천만원이고 연말까지 집행해야 해.'
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=30).run()
    app.chat_input(key='cw_message').set_value(question).run()
    assert not app.exception and not app.session_state['cw_state']['result']
    assert next(b for b in app.button if b.label=='계획표의 조건·가정을 확인하고 계산').disabled
    source_table=next(d.value for d in app.dataframe if '매칭' in d.value.columns)
    assert set(source_table['재원'])=={'국비','구비'} and set(source_table['금액'])=={'30,000,000원','20,000,000원'}
    answer='재원별 매칭비율 없음. 전액 집행 의무 없음. 국비는2027년1월에3천만원 교부. 구비는2027년1월에2천만원 교부. 국비는2027년12월 잔액 소멸. 구비는전체 기간 이월 가능.'
    app.chat_input(key='cw_message').set_value(answer).run()
    assert not app.exception
    next(b for b in app.button if b.label==PUBLIC).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    result=app.session_state['cw_state']['result']
    assert result['document']['schema']==3 and {f['name'] for f in result['document']['request']['funds']}=={'국비','구비'}
    app.button(key='cw_result_details').click().run()
    app.radio(key='cw_result_detail_tab').set_value('저장').run()
    assert not app.exception and {button.key for button in app.get('download_button')}=={'cw_html','cw_csv','cw_json'}
