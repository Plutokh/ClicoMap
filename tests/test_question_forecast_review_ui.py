from streamlit.testing.v1 import AppTest


def test_period_review_reaches_compact_results_history_and_assurance(monkeypatch,tmp_path):
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from scripts.research.audit_question_flows import resources
    owner=new_id()
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    store=HistoryStore(tmp_path/'review.sqlite3')
    monkeypatch.setattr(ui,'HistoryStore',lambda *a:store)
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=45).run()
    app.chat_input(key='cw_message').set_value('2026년5월부터10월까지 PM2.5 예측 정확도를 비교해줘').run()
    assert not app.exception and not app.session_state['cw_state']['result']
    app.chat_input(key='cw_message').set_value('서울 강남구야').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.session_state['cw_state']['result']['kind']=='forecast_review'
    assert [t.label for t in app.tabs]==['모델별 오차','고농도·급상승','예측·관측','학습 경계·한계']
    assert len(app.dataframe[0].value)==7 and len(app.get('download_button'))==3 and len(app.chat_input)==1
    assert store.analyses(owner)
    app.chat_input(key='cw_message').set_value('고농도인 날은 얼마나 과소예측했어?').run()
    assert not app.exception
    assert app.metric[2].value=='0/1 지역·일'
    app.button(key='cw_to_conditions').click().run()
    assert not app.exception and app.session_state['cw_view']=='조건·근거'
    app.segmented_control(key='cw_view').set_value('AI·계산 검증').run()
    assert not app.exception
    assert '동결 예측7종' in str(app.dataframe[1].value)
