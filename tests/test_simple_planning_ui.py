"""Progressive disclosure must preserve edited defaults and registered plans."""
from copy import deepcopy

from streamlit.testing.v1 import AppTest

from planning_support import ROOT, doc, data
from clicomap.planning.drafts import new_draft
from clicomap.planning.documents import dumps, parse_document, is_stale


def test_first_visit_hides_details_and_uses_engine_defaults(app):
    fresh = AppTest.from_file(str(ROOT / 'clicomap/app.py'), default_timeout=90).run()
    assert not fresh.exception
    fresh.radio(key='view_mode').set_value('Scenario').run()
    labels = {'배출 계산', '지역 현황과 자료 출처',
              '입력 방식 변경 · 시행 자료로 세부 산정',
              '세부 설정 · 배출·농도·건강·비용'}
    sections = {e.label: e for e in fresh.expander}
    assert labels <= sections.keys()
    assert all(not sections[label].proto.expanded for label in labels)
    assert fresh.selectbox(key='pw_reference_mode')
    assert fresh.text_input(key='pw_name')
    defaults = new_draft('emissions', fresh.selectbox(key='pw_region').value)
    for field in ('activity', 'factor'):
        assert fresh.number_input(key=f'pw_{field}').value == defaults[field]
    for field in ('max_km', 'decay_km'):
        assert fresh.slider(key=f'pw_{field}').value == defaults[field]
    assert not any(s.key == 'pw_spill' for s in fresh.slider)
    assert fresh.button(key='pw_reset_defaults').disabled
    assert sum('등록 정책 0개' in item.value for item in fresh.markdown) == 2
    assert fresh.button(key='pw_new_A') and fresh.button(key='pw_new_B')
    assert fresh.number_input(key='long_term_rp_action_amount').value == 0.


def test_custom_values_survive_policy_save_mode_switch_import_and_reset(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='long_term_rp_input_mode').set_value('emission_goal').run()
    app.text_input(key='pw_name').set_value('종로 정책 검토').run()
    app.number_input(key='pw_activity').set_value(7.)
    app.number_input(key='pw_factor').set_value(2.)
    app.slider(key='pw_decay_km').set_value(90.)
    # A compatibility value from a saved plan remains round-trippable, without
    # exposing a control that does not affect the current calculation.
    app.session_state['pw_spill'] = .55
    app.run()
    app.number_input(key='long_term_rp_goal_reduction').set_value(10.).run()
    app.button(key='long_term_rp_submit').click().run()
    app.button(key='pw_copy_b').click().run()
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, 'long_term'))
    assert before['draft']['name'] == '종로 정책 검토'
    assert before['draft']['activity'] == 7.
    assert before['calculation']['input']['spill'] == .55
    assert len(before['draft']['plans']['A']) == len(before['draft']['plans']['B']) == 1

    app.radio(key='pw_mode').set_value('short_term').run()
    app.radio(key='pw_mode').set_value('long_term').run()
    assert app.number_input(key='pw_activity').value == 7.
    assert app.slider(key='pw_decay_km').value == 90.
    assert doc(app, 'long_term')['draft']['spill'] == .55

    restored, _ = parse_document(dumps(before), data.load_geography().sgg_code.tolist(), [])
    app.session_state['planning_documents']['long_term'] = restored
    app.session_state['planning_pending_import'] = 'long_term'
    app.run()
    assert doc(app, 'long_term')['draft']['spill'] == .55
    before = deepcopy(doc(app, 'long_term'))
    app.button(key='pw_reset_defaults').click().run()
    current = doc(app, 'long_term')
    defaults = new_draft('emissions', current['draft']['region'])
    for field in ('activity', 'factor', 'background', 'max_km', 'decay_km'):
        assert current['draft'][field] == defaults[field]
    assert current['draft']['spill'] == .55
    for field in ('plans', 'region', 'year', 'end_year', 'pollutant', 'name', 'b_enabled'):
        assert current['draft'][field] == before['draft'][field]
    assert current['calculation'] == before['calculation']
    assert is_stale(current['calculation'], current['draft'], current['calculation']['versions'])
    assert app.button(key='pw_reset_defaults').disabled
