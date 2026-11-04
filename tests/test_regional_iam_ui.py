"""The public evidence flow works without an API key or a policy calculation."""
from streamlit.testing.v1 import AppTest


def test_region_switch_observations_and_downloads():
    app=AppTest.from_string('from clicomap.dashboard.regional_iam import render\nrender()').run(timeout=30)
    assert not app.exception
    assert app.metric[0].value=='90.69명'
    assert len(app.get('download_button'))==3
    assert any('조건부' in v.value for v in app.warning)
    app.selectbox(key='iam_receptor').set_value('KW').run(timeout=30)
    assert not app.exception
    assert len(app.get('plotly_chart'))==2
    assert float(app.metric[0].value.removesuffix('명'))>0


def test_missing_data_is_informative(monkeypatch):
    import clicomap.dashboard.regional_iam as ui
    def fail():raise ValueError('changed source')
    monkeypatch.setattr(ui,'load_regional_iam',fail)
    app=AppTest.from_string('from clicomap.dashboard.regional_iam import render\nrender()').run(timeout=30)
    assert not app.exception
    assert len(app.metric)==0
    assert any('계속 사용할 수' in v.value for v in app.warning)


def test_workspace_keeps_question_state_when_opening_evidence(monkeypatch):
    from copy import deepcopy
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:({'regions':[]},[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()').run(timeout=30)
    before=deepcopy(app.session_state['cw_state'])
    app.session_state['cw_next_view']='대기·건강'
    app.run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='대기·건강'
    assert len(app.get('download_button'))==3
    assert app.session_state['cw_state']==before
    assert len(app.chat_input)==1
    app.session_state['cw_next_view']='대화';app.run(timeout=30)
    assert not app.exception and not app.get('download_button')
    assert app.session_state['cw_state']==before


def test_health_conversation_result_and_new_project_ui(monkeypatch):
    from copy import deepcopy
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:({'regions':[]},[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()').run(timeout=30)
    app.chat_input[0].set_value('수도권 공개 연간 사례 건강편익').run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.metric[0].value.startswith('43.19')
    assert len(app.get('download_button'))==6
    frozen=deepcopy(app.session_state['cw_state']['result'])
    assert app.tabs[0].label=='건강·편익'
    assert {'농도·노출','과거 관측','검증 현황','근거·가정'}<={t.label for t in app.tabs}
    app.session_state['cw_next_view']='대기·건강';app.run(timeout=30)
    app.selectbox(key='iam_receptor').set_value('KW').run(timeout=30)
    app.session_state['cw_next_view']='결과';app.run(timeout=30)
    assert not app.exception and app.metric[0].value.startswith('43.19')
    assert app.session_state['cw_state']['result']==frozen
    app.chat_input[0].set_value('공개 사례 말고 서울 강남구 신규 정책의 이틀간 전체 주민 건강편익').run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert not app.metric
    assert {'필요 자료','계산 범위','질문의 조건·근거'}=={t.label for t in app.tabs}
    assert '확정 계산하지 않았' in app.session_state['cw_state']['result']['summary']
    assert len(app.chat_input)==1
    app.session_state['cw_next_view']='대화';app.run(timeout=30)
    assert not app.exception
    assert app.button(key='cw_show_result')
    assert any(row['result']==frozen for row in app.session_state['cw_state']['history'])
    app.session_state['cw_next_view']='조건·근거';app.run(timeout=30)
    assert not app.exception and len(app.get('download_button'))==3  # Frozen earlier analysis remains downloadable.
