"""Emergency-plan valuation survives edits, mode changes and file import."""
from copy import deepcopy
from planning_support import doc, data
from clicomap.planning.documents import dumps, parse_document, is_stale
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html


def test_acute_results_save_replay_and_old_plan_does_not_auto_enable(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.radio(key='short_term_rp_input_mode').set_value('policy_action_v1').run()
    app.number_input(key='short_term_rp_action_amount').set_value(20.).run()
    app.button(key='short_term_rp_submit').click().run()
    app.button(key='pw_copy_b').click().run()
    app.button(key='pw_calculate').click().run()
    d = deepcopy(doc(app, 'short_term'))
    c = d['calculation']
    assert c['acute_health_result']['plans'][0]['status'] == 'complete'
    assert c['acute_health_result']['plans'][0]['avoided_cases']['central'] > 0
    assert not c['impact']['health_totals']  # No annual chronic health applied.
    restored, _ = parse_document(dumps(d), data.load_geography().sgg_code.tolist(), [])
    assert restored['calculation']['acute_health_result'] == c['acute_health_result']
    assert '단기 건강편익 · 연구 대표값' in report_html(c, {})
    assert '단기 건강편익 · 연구 대표값' in detailed_report_html(c, {})
    app.number_input(key='pw_acute_pm25_per_1000_tpy').set_value(0.).run()
    assert is_stale(doc(app, 'short_term')['calculation'], doc(app, 'short_term')['draft'], c['versions'])
    app.button(key='pw_calculate').click().run()
    assert doc(app, 'short_term')['calculation']['acute_health_result']['plans'][0]['avoided_cases']['central'] == 0
    legacy = deepcopy(d)
    legacy['draft'].pop('acute_health')
    legacy['calculation'] = None
    app.session_state['planning_documents']['short_term'] = legacy
    app.session_state['planning_pending_import'] = 'short_term'
    app.run()
    assert not app.checkbox(key='pw_acute_enabled').value
    assert 'acute_health' not in doc(app, 'short_term')['draft']
    app.checkbox(key='pw_acute_enabled').check().run()
    assert 'acute_health' in doc(app, 'short_term')['draft']
    app.radio(key='pw_mode').set_value('long_term').run()
    assert 'acute_health' not in doc(app, 'long_term')['draft']
    app.radio(key='pw_mode').set_value('short_term').run()
    assert app.checkbox(key='pw_acute_enabled').value
