from streamlit.testing.v1 import AppTest

from clicomap.assistant.forecast_conversation import LATEST
from portfolio_support import resources


def test_chat_to_archive_result_report_and_pinned_composer(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()').run(timeout=30)
    app.chat_input[0].set_value('서울 강남구 내일 PM2.5 예상 범위는?').run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='대화'
    choice=next(b for b in app.button if b.label==LATEST)
    choice.click().run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.metric[0].value=='16.6 µg/m³' and app.metric[2].value=='15.9 µg/m³'
    assert len(app.get('plotly_chart'))==1 and len(app.get('download_button'))==3 and len(app.chat_input)==1
    assert any('현재 예보 아님' in c.value for c in app.caption)


def test_finetuning_question_opens_model_comparison(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()').run(timeout=30)
    app.chat_input[0].set_value('Timestral 미세조정으로 고농도 예측이 좋아졌어?').run(timeout=30)
    app.button(key='cw_forecast_models').click().run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='내일 농도'
    assert app.session_state['outlook_compare_view']=='미세조정 검토'
    assert len(app.dataframe[0].value)==4
    assert any('기본 모형도 유지' in c.value for c in app.caption)
