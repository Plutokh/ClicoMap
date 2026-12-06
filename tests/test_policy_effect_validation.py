import json
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.policy_effect_validation_question import try_respond
from clicomap.reporting.calculation_record import build as calculation_columns
from clicomap.reporting.policy_effect_validation import PUBLIC_QUESTION, build


def test_fixed_real_cases_keep_their_units_evaluation_scope_and_disagreement():
    result = build(PUBLIC_QUESTION)
    validate_result(result)
    document = result['document']
    assert not document['unavailable']
    seoul, road, farm = document['cases'].values()
    assert len({case['sector'] for case in document['cases'].values()}) == 3
    assert [row['period'] for row in seoul['rows'] if row['scored']] == ['2018-01-15','2018-01-17','2018-01-18']
    assert len(seoul['rows']) == 6 and seoul['unit'] == 'µg/m³'
    assert seoul['stats']['modeled_reduction'] == pytest.approx(.9630416666666678)
    assert seoul['stats']['observed_contrast'] is None and seoul['stats']['mae'] > seoul['stats']['original_mae']

    assert [row['label'] for row in road['rows']] == ['대학로','도안대로','온천동로','원신흥로']
    assert road['stats']['observed_contrast'] == pytest.approx(67.25)
    assert road['stats']['mae'] == pytest.approx(15.510479041916167)
    assert road['rows'][1]['applied'] == pytest.approx(84 * (81 / 167))
    assert '같은 시간대' in road['limits']

    assert not farm['rows'][0]['scored'] and farm['rows'][0]['applied'] is None
    assert farm['unit'] == 'g/두/일'
    assert farm['stats']['applied'] == pytest.approx(25.9 * 6.6 / 13.8)
    assert farm['stats']['modeled_reduction'] > 0 and farm['stats']['observed_contrast'] == pytest.approx(-7.8)
    assert '각 1개' in farm['limits']

    changed = deepcopy(result)
    changed['document']['cases']['buyeo-recharge']['rows'][-1]['observed'] = 12.39
    with pytest.raises(ValueError,match='보존한 시행 사례'):
        validate_result(changed)


@pytest.mark.parametrize(('text','selected','expected'), [
    ('서울 차량 2부제 모의와 실제 관측 비교', 'seoul-rotation', '24.78 µg/m³'),
    ('대전 유성구 도로청소 추정과 관측을 비교해줘', 'daejeon-cleaning', '67.25 µg/m³ 감소'),
    ('부여 액비순환 적용·미적용을 검증해줘', 'buyeo-recharge', '7.80 g/두/일 증가'),
])
def test_historical_comparison_saves_a_replayable_calculation(text, selected, expected):
    state = try_respond(None, text)
    result = state['result']
    assert state['view_request'] == '결과' and result['document']['selected'] == selected
    assert expected in result['summary']
    validate_result(result)
    inputs, equations, outputs = calculation_columns(result)
    assert inputs[0].expression == result['document']['cases'][selected]['title']
    assert equations[0].expression == result['document']['cases'][selected]['calculation']
    assert any(value.label == '실제 관측' for value in outputs)


def test_other_policy_requests_keep_their_routes():
    assert try_respond(None,'2020년 서울 차량 2부제 정책 효과 검증') is None
    assert try_respond(None,'대전 도로청소를 내년에 하면 얼마나 줄어드는지 검토해줘') is None
    assert try_respond(None,'대전 유성구 도로 청소 전후 실측을 알려줘') is None


def test_first_analysis_switches_cases_and_opens_formula_in_one_click(monkeypatch, tmp_path):
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=new_id(),persistent=False))
    monkeypatch.setattr(ui,'HistoryStore',lambda *_:HistoryStore(tmp_path/'policy-validation.sqlite3'))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=45).run()
    app.button(key='cw_public_policy_validation').click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert [metric.value for metric in app.metric] == ['50.24 µg/m³','49.28 µg/m³','65.77 µg/m³']
    assert any('24.78' in text.value for text in app.markdown)
    assert any('50% 감소' in text.value for text in app.caption)
    chart = next(node for node in app.get('plotly_chart') if node.key=='cw_policy_validation_chart')
    assert len(json.loads(chart.proto.spec)['data']) == 3
    app.segmented_control(key='cw_validation_rotation_mode').set_value('기상 반영·관측').run()
    assert not app.exception and len(app.get('deck_gl_json_chart')) == 2
    app.selectbox(key='cw_validation_rotation_date').select('2018-01-18').run()
    assert not app.exception and any('8.94 → 7.64' in text.value for text in app.caption)
    chart = next(node for node in app.get('plotly_chart') if node.key=='cw_policy_validation_chart')
    assert json.loads(chart.proto.spec)['layout']['shapes'][0]['x0'] == 18
    next(widget for widget in app.segmented_control if widget.label == '검증 사례').set_value('buyeo-recharge').run()
    assert not app.exception and app.metric[2].value == '33.70 g/두/일'
    assert any('7.80 g/두/일 증가' in text.value for text in app.markdown)
    app.button(key='cw_policy_validation_open').click().run()
    assert not app.exception and any('25.9 × (6.6 ÷ 13.8)' in node.value for node in app.code)
    app.button(key='cw_docked_panel_close').click().run()
    assert not app.exception and not app.code
