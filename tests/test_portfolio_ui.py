import json
from streamlit.testing.v1 import AppTest
from clicomap.dashboard import conversation_workspace as ui
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.reporting.municipal_brief import validate
from portfolio_support import resources
from municipal_support import context


def test_natural_portfolio_flow_results_and_history_exports(monkeypatch):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False));monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    assert app.get('file_uploader')[0].proto.label=='사업보고서'
    app.chat_input(key='cw_message').set_value('서울 강남구에서 3년 예산 1억원으로 어떤 정책을 실행할까? NOx 우선. 버스3대 보일러60대').run()
    assert not app.exception and not app.session_state['cw_state']['result']
    next(b for b in app.button if b.label==CONFIRM).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    state=app.session_state['cw_state'];revision=state['revision'];review=app.session_state['cw_reviews'][str(revision)]
    assert validate(json.loads(json.dumps(review)))==review
    assert {'cw_portfolio_tradeoffs','cw_portfolio_history_chart'}<={p.key for p in app.get('plotly_chart')}
    assert len(app.get('download_button'))==3
    text='\n'.join(m.value for m in [*app.markdown,*app.subheader])
    assert all(t in text for t in ('예산 배분과 실행 대수','질문 해석·효과 근거·가정'))
    assert '공동 물질' in {t.label for t in app.tabs}
    assert {'배분 근거','다른 사업 검토'}<={t.label for t in app.tabs}
    assert sum(b.label=='검토하기' for b in app.button)==4
    assert app.tabs[0].label=='실행 대안' and len(app.tabs)>=6
    app.session_state['dark_mode']=True;app.run();assert not app.exception
    for chart in app.get('plotly_chart'):
        assert chart.proto.theme=='' and json.loads(chart.proto.spec)['layout']['font']['color']=='#e8eaed'
    app.chat_input(key='cw_message').set_value('단일 정책만').run();assert not app.exception
    assert app.session_state['cw_reviews'][str(revision)]==review
    assert app.session_state['cw_state']['result']['document']['request']['allow_mix'] is False
    app.chat_input(key='cw_message').set_value('버스 -3대').run()
    assert not app.exception and app.session_state['cw_state']['result'] is None
    assert all(b.key.startswith('cw_past_') for b in app.get('download_button'))
