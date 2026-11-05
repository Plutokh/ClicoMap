"""Dedicated project journeys with exact synthetic inventories and file contracts."""
from copy import deepcopy
from dataclasses import asdict
from datetime import date
import json

import pytest
from streamlit.testing.v1 import AppTest

from planning_support import ROOT, doc, data
from clicomap.planning.documents import dumps, parse_document
from clicomap.planning.drafts import new_draft
from clicomap.planning.validation import validate_draft
from clicomap.scenarios.regional import PolicyScenario


def ekey(app, name):
    return f'{app.radio(key="pw_mode").value}_{name}'


def project(app, kind):
    app.radio(key='pw_mode').set_value(kind).run()
    assert not app.exception
    return app


def add_ev(app):
    app.slider(key=ekey(app, 'rp_reduction')).set_value(20.).run()
    app.slider(key=ekey(app, 'rp_coverage')).set_value(100.).run()
    app.button(key=ekey(app, 'rp_submit')).click().run()
    assert not app.exception


def add_restriction(app):
    app.slider(key=ekey(app, 'rp_reduction')).set_value(50.).run()
    app.slider(key=ekey(app, 'rp_coverage')).set_value(20.).run()
    app.text_input(key=ekey(app, 'rp_target_group')).set_value('테스트 차량군').run()
    app.slider(key=ekey(app, 'rp_excluded')).set_value(10.).run()
    app.slider(key=ekey(app, 'rp_compliance')).set_value(80.).run()
    app.slider(key=ekey(app, 'rp_activity_reduction')).set_value(100.).run()
    calendar_key = ekey(app, 'rp_active_dates')
    options = list(app.session_state[calendar_key])
    app.button(key='calendar:' + calendar_key + '_none').click().run()
    for index in (0, 2, 5):
        month_key = calendar_key + '_month'
        if app.session_state[month_key] != options[index][:7]:
            app.selectbox(key=month_key).set_value(options[index][:7]).run()
        app.button(key='calendar:' + calendar_key + '_day_' + options[index]).click().run()
    app.button(key=ekey(app, 'rp_submit')).click().run()
    assert not app.exception


def test_new_session_defaults_to_long_term(app):
    fresh = AppTest.from_file(str(ROOT / 'clicomap/app.py'), default_timeout=90).run()
    assert not fresh.exception
    fresh.radio(key='view_mode').set_value('Scenario').run()
    assert fresh.radio(key='pw_mode').value == 'long_term'
    assert set(fresh.selectbox(key=ekey(fresh, 'rp_kind')).options) == {'전기차 전환', '사업장 저감시설 도입'}


def test_long_term_yearly_cumulative_and_ev_deployment(app):
    project(app, 'long_term')
    app.selectbox(key='pw_year').set_value(2026).run()
    app.selectbox(key='pw_end_year').set_value(2028).run()
    add_ev(app)
    app.button(key='pw_copy_b').click().run()
    app.button(key='edit_regional_policies_b_0').click().run()
    app.number_input(key=ekey(app, 'rp_ramp')).set_value(24).run()
    app.button(key=ekey(app, 'rp_submit')).click().run()
    app.button(key='pw_calculate').click().run()
    calculation = doc(app, 'long_term')['calculation']
    local = [r for r in calculation['records'] if r['region'] == calculation['input']['region']]
    assert local[0]['reduction_tonnes'] == pytest.approx(60.)
    assert 0 < local[1]['reduction_tonnes'] < 60.
    assert local[0]['evaluated_days'] == 1096
    assert len(calculation['series']) == 18
    reopened, _ = parse_document(dumps(doc(app, 'long_term')), data.load_geography().sgg_code.tolist(), [])
    assert dumps(reopened) == dumps(doc(app, 'long_term'))


def test_short_term_odd_even_calendar_and_period_total(app):
    project(app, 'short_term')
    assert set(app.selectbox(key=ekey(app, 'rp_kind')).options) == {'차량 2부제', '사업장 일시 가동제한'}
    add_restriction(app)
    app.button(key='pw_calculate').click().run()
    calculation = doc(app, 'short_term')['calculation']
    local = next(r for r in calculation['records'] if r['region'] == calculation['input']['region'])
    assert local['reduction_tonnes'] == pytest.approx(100 / 365 * .072 * 3)
    assert (local['evaluated_days'], local['scheduled_days'], local['active_days']) == (7, 3, 3)
    assert len(calculation['series']) == 7
    assert sum(r['reduction_tonnes'] == 0 for r in calculation['series']) == 4
    assert any('시행 3일' in c.value for c in app.caption)
    reopened, _ = parse_document(dumps(doc(app, 'short_term')), data.load_geography().sgg_code.tolist(), [])
    assert dumps(reopened) == dumps(doc(app, 'short_term'))


def test_modes_preserve_documents_and_pending_editors(app):
    project(app, 'long_term')
    add_ev(app)
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, 'long_term'))
    app.button(key='edit_regional_policies_0').click().run()
    app.slider(key=ekey(app, 'rp_reduction')).set_value(30.).run()
    project(app, 'short_term')
    assert app.slider(key=ekey(app, 'rp_reduction')).value == 0.
    assert app.slider(key=ekey(app, 'rp_coverage')).value == 0.
    assert app.date_input(key=ekey(app, 'rp_end')).value == app.date_input(key='pw_end_date').value
    add_restriction(app)
    project(app, 'long_term')
    assert doc(app, 'long_term') == before
    assert app.slider(key=ekey(app, 'rp_reduction')).value == 30.
    assert app.button(key='pw_calculate').disabled
    next(b for b in app.button if b.label == '수정 취소').click().run()
    assert app.slider(key=ekey(app, 'rp_reduction')).value == 20.
    project(app, 'short_term')
    assert len(doc(app, 'short_term')['draft']['plans']['A']) == 1


def test_short_term_zero_compliance_hours_and_stale_result(app):
    project(app, 'short_term')
    add_restriction(app)
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, 'short_term')['calculation'])
    app.button(key='edit_regional_policies_0').click().run()
    app.slider(key=ekey(app, 'rp_compliance')).set_value(0.).run()
    app.slider(key=ekey(app, 'rp_hours')).set_value((6, 21)).run()
    assert app.slider(key=ekey(app, 'rp_time_activity')).value == 0
    app.slider(key=ekey(app, 'rp_time_activity')).set_value(80.).run()
    app.button(key=ekey(app, 'rp_submit')).click().run()
    assert doc(app, 'short_term')['calculation'] == before
    app.button(key='pw_calculate').click().run()
    rows = doc(app, 'short_term')['calculation']['records']
    assert all(r['reduction_tonnes'] == 0 for r in rows)
    assert rows[0]['scheduled_days'] == 3 and rows[0]['active_days'] == 0


def test_short_industry_and_invalid_period_preserve_snapshot(app):
    project(app, 'short_term')
    app.selectbox(key=ekey(app, 'rp_kind')).set_value('사업장 일시 가동제한').run()
    app.slider(key=ekey(app, 'rp_reduction')).set_value(20.).run()
    app.slider(key=ekey(app, 'rp_coverage')).set_value(100.).run()
    app.button(key=ekey(app, 'rp_submit')).click().run()
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, 'short_term')['calculation'])
    app.date_input(key='pw_end_date').set_value(date(2026, 3, 1)).run()
    assert app.button(key='pw_calculate').disabled
    assert app.error and doc(app, 'short_term')['calculation'] == before


def test_project_file_rejects_mixed_effects_and_tampered_series(app):
    draft = new_draft('emissions', '11110', project_kind='long_term')
    draft['plans']['A'] = [asdict(PolicyScenario('industrial_control', ('11110',), '2026-01-01', '2026-01-02', 20., effect_mode='temporary'))]
    with pytest.raises(ValueError, match='혼합'):
        validate_draft(draft, ['11110'], [])
    project(app, 'short_term')
    add_restriction(app)
    app.button(key='pw_calculate').click().run()
    document = deepcopy(doc(app, 'short_term'))
    document['calculation']['series'][0]['reduction_tonnes'] = 999
    with pytest.raises(ValueError, match='합계'):
        parse_document(dumps(document), data.load_geography().sgg_code.tolist(), [])


def test_v4_keeps_original_inputs_and_calculation_hash(app):
    app.number_input(key='pw_rate_A').set_value(20.).run()
    app.button(key='pw_calculate').click().run()
    document = deepcopy(doc(app))
    document['schema_version'] = 4
    from clicomap.planning.documents import fingerprint
    for draft in [document['draft'], document['calculation']['input']]:
        draft.pop('project_kind')
        draft.pop('end_year')
    document['calculation']['input_hash'] = fingerprint(document['calculation']['input'])
    reopened, _ = parse_document(json.dumps(document), data.load_geography().sgg_code.tolist(), ['11', '26', '44'])
    assert reopened == document
