"""Complete opt-in, edit, stale, mode and saved-plan road comparison journeys."""
from copy import deepcopy
from dataclasses import asdict

import pytest
from planning_support import doc, data
from clicomap.planning.documents import make_document, dumps, parse_document
from clicomap.planning.drafts import new_draft
from clicomap.scenarios.regional import PolicyScenario


def test_road_profile_sensitivity_edit_replay_and_opt_out(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    draft = deepcopy(doc(app, 'short_term')['draft'])
    draft['b_enabled'] = True
    for plan, compliance in (('A', .8), ('B', .7)):
        draft['plans'][plan] = [asdict(PolicyScenario('vehicle_restriction', (draft['region'],),
            draft['start'], draft['end'], 50., effect_mode='temporary', compliance_fraction=compliance,
            target_group='화면 검수 차량군', pollutants=('NOx',)))]
    app.session_state['planning_documents']['short_term'] = make_document(draft)
    app.session_state['planning_pending_import'] = 'short_term'
    app.run()
    app.radio(key='pw_analysis_type').set_value('road').run()
    assert not app.exception
    app.selectbox(key='pw_road_profile_mode').set_value('calendar').run()
    app.number_input(key='pw_road_weekend').set_value(.5).run()
    app.text_area(key='pw_road_source').set_value('테스트 활동 가정').run()
    app.number_input(key='pw_road_A_높음').set_value(90.).run()
    app.number_input(key='pw_road_B_높음').set_value(100.).run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    calculation = doc(app, 'short_term')['calculation']
    assert calculation['road_analysis']['ranking_changes']
    assert calculation['road_analysis']['break_even']['b_compliance'] == pytest.approx(.8)
    assert any('80.00%' in item.value for item in app.markdown)
    restored, _ = parse_document(dumps(doc(app, 'short_term')), data.load_geography().sgg_code.tolist(), [])
    assert dumps(restored['calculation']) == dumps(calculation)
    app.number_input(key='pw_road_weekend').set_value(.2).run()
    assert doc(app, 'short_term')['calculation'] == calculation
    assert any('설정이 변경되었거나' in item.value for item in app.warning)
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    assert doc(app, 'short_term')['calculation']['road_analysis']['profile']['weekend'] == .2
    saved = deepcopy(doc(app, 'short_term')['draft']['road_comparison'])
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_mode').set_value('short_term').run()
    assert not app.exception
    assert doc(app, 'short_term')['draft']['road_comparison'] == saved
    assert app.number_input(key='pw_road_weekend').value == .2
    app.radio(key='pw_analysis_type').set_value('standard').run()
    assert 'road_comparison' not in doc(app, 'short_term')['draft']
    app.button(key='pw_calculate').click().run()
    assert not app.exception and 'road_analysis' not in doc(app, 'short_term')['calculation']
