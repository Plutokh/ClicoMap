"""A failed live-style intake must still ask for missing policy context."""
import json
from streamlit.testing.v1 import AppTest
from clicomap.assistant import provider
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.dashboard import conversation_workspace as ui
from clicomap.reporting.municipal_brief import validate,exports
from portfolio_support import resources
from municipal_support import context


def test_incomplete_ai_output_recovers_short_question_through_visible_dialogue(monkeypatch):
    calls=[]
    def incomplete(*args,**kwargs):
        calls.append(True)
        raise provider.ProviderError('output_incomplete')
    monkeypatch.setattr(provider,'request_json',incomplete)
    monkeypatch.setattr(ui,'_settings',lambda:(object(),True))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value('NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘').run()
    state=app.session_state['cw_state']
    assert not app.exception and state['route']=='portfolio'
    assert state['extraction']['failure_code']=='output_incomplete'
    assert '완료되기 전에 종료' in state['messages'][-1]['content']
    assert '시군구' in state['clarification']['prompt']
    for answer,required in [('서울 강남구','연수'),('3년','예산 상한은 필요하지')]:
        app.chat_input(key='cw_message').set_value(answer).run()
        assert not app.exception and not app.session_state['cw_state']['result']
        assert required in app.session_state['cw_state']['clarification']['prompt']
    assert 'budget_million' not in app.session_state['cw_state']['fields']
    next(b for b in app.button if b.label==CONFIRM).click().run()
    state=app.session_state['cw_state'];assert not app.exception and app.session_state['cw_view']=='결과'
    assert state['result']['document']['request']['minimum_tonnes']=={'NOx':.1}
    assert state['result']['document']['request']['mode']=='min_cost'
    assert state['result']['kind']=='requirements'
    assert state['result']['document']['request']['budget_krw'] is None
    review=app.session_state['cw_reviews'][str(state['revision'])]
    assert review['interpretation']['steps'][0]['failure_code']=='output_incomplete'
    assert calls==[True]  # Explicit clarification replies do not wait on the same server again.
    assert any('앞선 AI 해석 실패' in c.value for c in app.caption)
    assert validate(json.loads(exports(review)['json']))==review


def test_valid_empty_ai_reply_is_not_presented_as_adopted_ai_conditions(monkeypatch):
    from clicomap.assistant.conversation import new_state,respond
    from clicomap.assistant.interpretation import create as lineage
    from clicomap.reporting.municipal_brief import create
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=[]))
    material=resources();q='서울 강남구에서3년 예산1억원으로 NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘'
    state=respond(new_state(),q,material,today='2026-10-28',use_llm=True,config=object())
    state=respond(state,CONFIRM,material,today='2026-10-28')
    review=create(state['result'],context(),lineage(state['result'],state['extraction']))
    app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.adaptive_result_board import render\nrender(st.session_state["review"])',default_timeout=90)
    app.session_state['review']=review;app.run()
    assert not app.exception and any('채택할 조건 없음' in c.value for c in app.caption)
    assert 'AI 응답은 수신했지만 채택한 조건이 없습니다' in exports(review)['html']
