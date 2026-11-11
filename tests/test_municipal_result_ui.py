import json
from streamlit.testing.v1 import AppTest

from clicomap.dashboard import conversation_workspace as ui
from clicomap.assistant.conversation_parse import local
from clicomap.reporting.municipal_brief import validate
from municipal_support import resources,context


def test_municipal_welcome_examples_and_result_board_followup_history_reset(monkeypatch):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=60).run()
    from clicomap.dashboard.policy_workbench import EXAMPLES

    assert not app.exception and all('공간에 맞는' not in title for group in EXAMPLES.values() for title,_ in group)
    for index, expected in ((0,'voc'),(1,'comparison')):
        _, question=EXAMPLES['효과 계산'][index]
        assert local(question,resources()['regions'])[0]==expected
    app.chat_input(key='cw_message').set_value('서울 강남구에서 이틀 동안 예산 2천만원으로 차량 운행제한과 사업장 가동조정을 비교해줘').run()
    assert app.session_state['cw_view']=='대화' and not app.session_state['cw_state']['result']
    next(b for b in app.button if b.label=='설명용 목표·비용 가정 사용').click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    state=app.session_state['cw_state'];revision=state['revision']
    review=app.session_state['cw_reviews'][str(revision)]
    assert validate(json.loads(json.dumps(review)))==review
    assert len(app.dataframe[0].value)==2 and any('물질' in d.value.columns and len(d.value)==9 for d in app.dataframe)
    assert {'cw_board_cost_chart','cw_board_history_chart'}<={p.key for p in app.get('plotly_chart')}
    text='\n'.join(m.value for m in app.markdown)
    assert '질문 해석·효과 근거·가정' in text
    assert app.tabs[0].label=='실행 대안'
    assert {'공동 물질','계산 조건','과거 관측','근거·가정'}<={tab.label for tab in app.tabs}
    app.session_state['dark_mode']=True
    app.run()
    assert not app.exception
    for chart in app.get('plotly_chart'):
        assert chart.proto.theme==''
        assert json.loads(chart.proto.spec)['layout']['font']['color']=='#e8eaed'
    assert app.session_state['cw_reviews'][str(revision)]==review
    app.chat_input(key='cw_message').set_value('예산 5천만원').run()
    assert not app.exception
    new=app.session_state['cw_state'];latest=app.session_state['cw_reviews'][str(new['revision'])]
    assert latest['result']['document']['best_ids']==['industrial_operation']
    assert app.session_state['cw_reviews'][str(revision)]==review
    app.chat_input(key='cw_message').set_value('차량 규제 -3일').run()
    assert not app.exception and app.session_state['cw_state']['result'] is None
    assert all(b.key.startswith('cw_past_') for b in app.get('download_button'))
    app.session_state['llm_api_key']='synthetic-session-key'
    app.button(key='cw_new').click().run()
    assert not app.exception and 'cw_reviews' not in app.session_state
    assert app.session_state['llm_api_key']=='synthetic-session-key' and not app.get('download_button')


def test_result_history_opens_for_calculated_region_and_does_not_change_result(monkeypatch):
    from clicomap.dashboard import history_replay
    import streamlit as st
    seen=[]
    def replay(region,names,project_kind):
        seen.append(region)
        st.write('과거 근거 지역 '+region)
    monkeypatch.setattr(history_replay,'_dialog',replay)
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=60).run()
    app.chat_input(key='cw_message').set_value('서울 강남구에서 이틀 동안 예산 2천만원으로 차량 운행제한과 사업장 가동조정을 비교해줘').run()
    next(b for b in app.button if b.label=='설명용 목표·비용 가정 사용').click().run()
    assert not app.exception
    before=app.session_state['cw_state']['result']['seal']
    app.button(key='pw_history_replay_open').click().run()
    assert not app.exception and seen[-1]=='11680'
    assert app.session_state['cw_state']['result']['seal']==before
    app.chat_input(key='cw_message').set_value('예산 5천만원').run()
    assert not app.exception
    assert not app.session_state['_past_evidence_open']
    assert app.session_state['cw_state']['result']['seal']!=before
