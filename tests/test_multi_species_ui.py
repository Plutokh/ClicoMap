from copy import deepcopy
from dataclasses import asdict
from clicomap.scenarios.regional import PolicyScenario
from clicomap.planning.drafts import evaluation_window
from clicomap.planning.documents import parse_document, dumps, is_stale
from clicomap.dashboard import planning_data as data


def test_enable_calculate_edit_copy_restore_and_exports(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    d = app.session_state['planning_documents']['short_term']['draft']
    start, end = evaluation_window(d)
    p = PolicyScenario('vehicle_restriction', (d['region'],), start, end, 20.,
        effect_mode='temporary', target_group='synthetic fleet', pollutants=('NOx',))
    app.session_state['regional_policies'] = [asdict(p)]
    app.run()
    app.radio(key='pw_analysis_type').set_value('multi').run()
    assert not app.exception
    d = app.session_state['planning_documents']['short_term']['draft']
    assert 'multi_species' in d and 'assessment' not in d
    app.button(key='pw_calculate').click().run()
    assert not app.exception and not app.error
    document = deepcopy(app.session_state['planning_documents']['short_term'])
    c = document['calculation']
    assert c and 'emission_analysis' in c
    assert any(b.label == '공동 농도모형 전달 자료 JSON' for b in app.get('download_button'))
    assert not any(b.key == 'pw_prepare_daily' for b in app.button)
    app.session_state['pw_result_details'] = True
    app.run()
    assert not app.exception
    reopened, _ = parse_document(dumps(document), data.load_geography().sgg_code.tolist(), [])
    assert dumps(reopened) == dumps(document)
    app.radio(key='pw_analysis_type').set_value('standard').run()
    changed = app.session_state['planning_documents']['short_term']['draft']
    assert 'multi_species' not in changed and is_stale(c, changed, c['versions'])
    app.radio(key='pw_analysis_type').set_value('multi').run()
    restored = app.session_state['planning_documents']['short_term']['draft']
    assert restored['multi_species']['profiles'] == document['draft']['multi_species']['profiles']
    assert not app.exception
