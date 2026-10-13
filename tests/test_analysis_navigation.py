"""Analysis switching preserves evidence while excluding incompatible requests."""
from copy import deepcopy
from planning_support import doc
from clicomap.planning.documents import make_document


def test_analysis_switch_restores_settings_and_keeps_previous_calculation(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.button(key='pw_calculate').click().run()
    original = deepcopy(doc(app, 'short_term'))
    app.radio(key='pw_analysis_type').set_value('road').run()
    app.selectbox(key='pw_road_profile_mode').set_value('calendar').run()
    app.number_input(key='pw_road_weekend').set_value(.3).run()
    road = deepcopy(doc(app, 'short_term')['draft']['road_comparison'])
    app.radio(key='pw_analysis_type').set_value('multi').run()
    draft = doc(app, 'short_term')['draft']
    assert 'multi_species' in draft and 'road_comparison' not in draft and 'assessment' not in draft
    assert any('다물질 원장을 검토 중' in item.value for item in app.info)
    assert doc(app, 'short_term')['calculation'] == original['calculation']
    app.radio(key='pw_analysis_type').set_value('road').run()
    draft = doc(app, 'short_term')['draft']
    assert 'multi_species' not in draft and draft['road_comparison'] == road
    assert draft['assessment'] == original['draft']['assessment']
    assert doc(app, 'short_term')['calculation'] == original['calculation']


def test_imported_plan_does_not_restore_another_documents_analysis(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    original = deepcopy(doc(app, 'short_term')['draft'])
    app.radio(key='pw_analysis_type').set_value('road').run()
    app.selectbox(key='pw_road_profile_mode').set_value('calendar').run()
    app.number_input(key='pw_road_weekend').set_value(.3).run()
    app.radio(key='pw_analysis_type').set_value('standard').run()
    app.session_state['planning_documents']['short_term'] = make_document(original)
    app.session_state['planning_pending_import'] = 'short_term'
    app.run()
    app.radio(key='pw_analysis_type').set_value('road').run()
    assert doc(app, 'short_term')['draft']['road_comparison']['profile']['mode'] == 'uniform'
