"""The public evidence flow works without an API key or a policy calculation."""
import json

import pytest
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


def test_policy_concentration_map_uses_paired_values_and_marks_public_coverage(monkeypatch):
    from copy import deepcopy
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.policy_concentration_map import PUBLIC_CASE

    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: ({'regions': []}, []))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',
                              default_timeout=45)
    app.query_params['view'] = 'policy-map'
    app.query_params['demo'] = '1'
    app.run()
    state = deepcopy(app.session_state['cw_state'])

    def plotted_values():
        deck = json.loads(app.get('deck_gl_json_chart')[0].proto.json)
        return {f['properties']['region']: f['properties']['value']
                for f in deck['layers'][0]['data']['features']}

    assert not app.exception and app.session_state['cw_view'] == '정책 농도 지도'
    region = 'cw_concentration_region_industrial'
    assert plotted_values() and not app.dataframe
    app.button(key='cw_concentration_details').click().run()
    assert app.selectbox(key=region).value == '44'
    assert set(app.dataframe[0].value['지역']) == {'경기도', '충청북도', '전라북도', '대전광역시', '세종특별자치시'}
    app.slider(key='cw_concentration_reduction').set_value(0.).run()
    assert app.metric[0].value == '0.000 µg/m³'
    layer = 'cw_concentration_layer_industrial'
    app.radio(key=layer).set_value('baseline').run()
    before = plotted_values()
    app.radio(key=layer).set_value('policy').run()
    assert len(before) == 17 and before == plotted_values()
    app.selectbox(key=region).set_value('43').run()
    app.slider(key='cw_concentration_reduction').set_value(20.).run()
    assert app.selectbox(key=region).value == '43'
    assert float(app.metric[0].value.split()[0]) != pytest.approx(0.)

    app.radio(key='cw_concentration_case').set_value(PUBLIC_CASE).run()
    assert not app.exception and not any(item.key == layer for item in app.radio)
    public = plotted_values()
    assert {code for code, value in public.items() if value is None} == {'50'}
    assert set(public) == {'SMA', 'CC', 'KW', 'HN', 'YN', '50'}
    app.button(key='cw_concentration_details').click().run()
    assert any('차이만 공개' in item.value for item in app.caption)
    assert app.session_state['cw_state'] == state
    app.button(key='app_home').click().run()
    assert not app.exception and app.session_state['cw_view'] == '대화'
    assert 'view' not in app.query_params and app.query_params['demo'] == ['1']
    assert any('미세먼지 정책 검토' in item.value for item in app.markdown)


def test_health_conversation_result_and_new_project_ui(monkeypatch):
    from copy import deepcopy
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:({'regions':[]},[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()').run(timeout=30)
    app.chat_input[0].set_value('수도권 공개 연간 사례 건강편익').run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.metric[0].value.startswith('43.19')
    assert not app.get('download_button')
    assert any(chart.key=='cw_result_public_iam_trend' for chart in app.get('plotly_chart'))
    assert len(app.get('deck_gl_json_chart'))==1
    frozen=deepcopy(app.session_state['cw_state']['result'])
    app.button(key='cw_result_details').click().run()
    assert app.tabs[0].label=='건강·편익'
    assert {'농도·노출','과거 관측','검증 현황','근거·가정'}<={t.label for t in app.tabs}
    app.button(key='cw_iam_open_map').click().run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='정책 농도 지도'
    app.button(key='cw_concentration_details').click().run(timeout=30)
    assert app.selectbox(key='cw_concentration_region_public').value=='SMA'
    assert app.session_state['cw_state']['result']==frozen
    app.session_state['cw_next_view']='대기·건강';app.run(timeout=30)
    app.selectbox(key='iam_receptor').set_value('KW').run(timeout=30)
    app.session_state['cw_next_view']='결과';app.run(timeout=30)
    assert not app.exception and app.metric[0].value.startswith('43.19')
    assert app.session_state['cw_state']['result']==frozen
    app.chat_input[0].set_value('공개 사례 말고 서울 강남구 신규 정책의 이틀간 전체 주민 건강편익').run(timeout=30)
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert not app.metric
    assert {'필요 자료','계산 범위'}=={t.label for t in app.tabs}
    assert app.button(key='cw_project_concentration_map')
    assert '확정 계산하지 않았' in app.session_state['cw_state']['result']['summary']
    assert len(app.chat_input)==1
    app.session_state['cw_next_view']='대화';app.run(timeout=30)
    assert not app.exception
    assert app.button(key='cw_show_result')
    assert any(row['result']==frozen for row in app.session_state['cw_state']['history'])
    app.session_state['cw_next_view']='조건·근거';app.run(timeout=30)
    assert not app.exception and len(app.get('download_button'))==3  # Frozen earlier analysis remains downloadable.
