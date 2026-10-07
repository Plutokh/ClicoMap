"""A/B editor journeys use synthetic inputs and the real Streamlit widget lifecycle."""
from copy import deepcopy
from datetime import date

import pytest

from planning_support import doc
from clicomap.planning.documents import is_stale


def key(app, name):
    return f'{app.radio(key="pw_mode").value}_rp_{name}'


def project(app, mode='long_term'):
    app.radio(key='pw_mode').set_value(mode).run()
    assert not app.exception


def add(app, kind, reduction=20.):
    app.selectbox(key=key(app, 'kind')).set_value(kind).run()
    app.slider(key=key(app, 'reduction')).set_value(reduction)
    app.slider(key=key(app, 'coverage')).set_value(100.).run()
    app.button(key=key(app, 'submit')).click().run()
    assert not app.exception and not app.error
    assert not app.button(key='pw_calculate').disabled


def two_policies(app):
    project(app)
    add(app, '전기차 전환')
    add(app, '사업장 저감시설 도입', 30.)
    assert len(doc(app, 'long_term')['draft']['plans']['A']) == 2


def test_copy_while_editing_cancels_unsaved_input_and_unlocks_comparison(app):
    two_policies(app)
    original = deepcopy(doc(app, 'long_term')['draft']['plans']['A'])
    app.button(key='edit_regional_policies_1').click().run()
    app.slider(key=key(app, 'reduction')).set_value(60.).run()
    assert app.button(key='pw_calculate').disabled
    app.button(key='pw_copy_b').click().run()
    assert not app.exception
    assert doc(app, 'long_term')['draft']['plans']['A'] == original
    assert doc(app, 'long_term')['draft']['plans']['B'] == original
    assert not app.button(key='pw_calculate').disabled
    assert 'regional_editing' not in app.session_state
    app.button(key='pw_calculate').click().run()
    assert {r['plan'] for r in doc(app, 'long_term')['calculation']['records']} == {'A', 'B'}


def test_nonfirst_b_edit_delete_and_stale_snapshot_are_independent(app):
    two_policies(app)
    original = deepcopy(doc(app, 'long_term')['draft']['plans']['A'])
    app.button(key='pw_copy_b').click().run()
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, 'long_term')['calculation'])
    app.button(key='edit_regional_policies_b_1').click().run()
    app.slider(key=key(app, 'reduction')).set_value(50.).run()
    app.button(key=key(app, 'submit')).click().run()
    assert not app.exception and not app.button(key='pw_calculate').disabled
    document = doc(app, 'long_term')
    assert document['draft']['plans']['A'] == original
    assert len(document['draft']['plans']['B']) == 2
    assert document['draft']['plans']['B'][1]['reduction_pct'] == 50.
    assert document['calculation'] == before
    assert is_stale(before, document['draft'], before['versions'])
    assert any('이전 계산 결과' in warning.value for warning in app.warning)
    app.button(key='delete_regional_policies_b_1').click().run()
    assert not app.exception
    assert doc(app, 'long_term')['draft']['plans']['A'] == original
    assert len(doc(app, 'long_term')['draft']['plans']['B']) == 1
    assert not app.button(key='pw_calculate').disabled


def test_nonfirst_edit_move_between_packages_is_single_save(app):
    two_policies(app)
    app.button(key='pw_copy_b').click().run()
    app.button(key='edit_regional_policies_1').click().run()
    app.selectbox(key=key(app, 'package')).set_value('regional_policies_b').run()
    app.slider(key=key(app, 'reduction')).set_value(45.).run()
    app.button(key=key(app, 'submit')).click().run()
    assert not app.exception and not app.error
    plans = doc(app, 'long_term')['draft']['plans']
    assert len(plans['A']) == 1 and len(plans['B']) == 3
    assert plans['B'][2]['reduction_pct'] == 45.
    app.button(key=key(app, 'submit')).click().run()
    assert not app.exception and app.error
    assert len(doc(app, 'long_term')['draft']['plans']['B']) == 3


def test_copy_replaces_shorter_target_while_editing_its_last_item(app):
    two_policies(app)
    app.button(key='pw_copy_b').click().run()
    app.selectbox(key=key(app, 'package')).set_value('regional_policies_b').run()
    add(app, '사업장 저감시설 도입', 80.)
    assert len(doc(app, 'long_term')['draft']['plans']['B']) == 3
    app.button(key='edit_regional_policies_b_2').click().run()
    app.slider(key=key(app, 'reduction')).set_value(90.).run()
    app.button(key='pw_copy_b').click().run()
    assert not app.exception
    assert 'regional_editing' not in app.session_state
    assert not app.button(key='pw_calculate').disabled
    plans = doc(app, 'long_term')['draft']['plans']
    assert plans['A'] == plans['B'] and len(plans['B']) == 2
    assert app.selectbox(key=key(app, 'package')).value == 'regional_policies_b'


def test_invalid_edit_stays_guarded_and_cancel_restores_saved_policy(app):
    two_policies(app)
    original = deepcopy(doc(app, 'long_term')['draft']['plans']['A'])
    app.button(key='edit_regional_policies_1').click().run()
    app.slider(key=key(app, 'reduction')).set_value(0.).run()
    app.button(key=key(app, 'submit')).click().run()
    assert not app.exception and app.error
    assert app.button(key='pw_calculate').disabled
    app.button(key=key(app, 'cancel')).click().run()
    assert not app.exception and not app.button(key='pw_calculate').disabled
    assert app.slider(key=key(app, 'reduction')).value == 30.
    assert doc(app, 'long_term')['draft']['plans']['A'] == original
    project(app, 'short_term')
    project(app)
    assert not app.exception and not app.button(key='pw_calculate').disabled


def test_unsaved_new_policy_can_reset_without_changing_saved_plans(app):
    two_policies(app)
    original = deepcopy(doc(app, 'long_term')['draft']['plans'])
    app.slider(key=key(app, 'reduction')).set_value(55.).run()
    assert app.button(key='pw_calculate').disabled
    app.button(key=key(app, 'reset')).click().run()
    assert not app.exception and not app.button(key='pw_calculate').disabled
    assert doc(app, 'long_term')['draft']['plans'] == original
    project(app, 'short_term')
    project(app)
    assert not app.exception and not app.button(key='pw_calculate').disabled


def test_hide_b_during_edit_does_not_move_policy_into_a(app):
    two_policies(app)
    app.button(key='pw_copy_b').click().run()
    before = deepcopy(doc(app, 'long_term')['draft']['plans'])
    app.button(key='edit_regional_policies_b_1').click().run()
    app.slider(key=key(app, 'reduction')).set_value(65.).run()
    app.toggle(key='pw_b_enabled').set_value(False).run()
    assert not app.exception
    assert 'regional_editing' not in app.session_state
    assert not app.button(key='pw_calculate').disabled
    assert doc(app, 'long_term')['draft']['plans'] == before
    project(app, 'short_term')
    project(app)
    assert doc(app, 'long_term')['draft']['plans'] == before
    app.button(key='pw_copy_b').click().run()
    assert not app.exception and not app.button(key='pw_calculate').disabled


@pytest.mark.parametrize('mode', ['long_term', 'short_term'])
@pytest.mark.parametrize('field', ['start', 'end'])
def test_cleared_policy_date_validates_and_recovers_without_exception(app, mode, field):
    project(app, mode)
    app.slider(key=key(app, 'reduction')).set_value(20.)
    app.slider(key=key(app, 'coverage')).set_value(100.).run()
    previous = app.date_input(key=key(app, field)).value
    app.date_input(key=key(app, field)).set_value(None).run()
    assert not app.exception
    assert any('날짜' in error.value for error in app.error)
    assert app.button(key='pw_calculate').disabled
    app.date_input(key=key(app, field)).set_value(previous).run()
    assert not app.exception
    app.button(key='pw_use_region').click().run()
    assert not app.button(key='pw_calculate').disabled


def test_short_term_schedule_changes_invalid_dates_and_kind_switch(app):
    project(app, 'short_term')
    app.slider(key=key(app, 'reduction')).set_value(50.)
    app.slider(key=key(app, 'coverage')).set_value(20.)
    app.text_input(key=key(app, 'target_group')).set_value('공공 차량')
    app.slider(key=key(app, 'compliance')).set_value(80.)
    app.slider(key=key(app, 'activity_reduction')).set_value(100.).run()
    start = app.date_input(key=key(app, 'start')).value
    calendar_key = key(app, 'active_dates')
    app.button(key='calendar:' + calendar_key + '_none').click().run()
    app.button(key='calendar:' + calendar_key + '_day_' + str(start)).click().run()
    app.slider(key=key(app, 'hours')).set_value((6, 21)).run()
    app.slider(key=key(app, 'time_activity')).set_value(70.).run()
    app.button(key=key(app, 'submit')).click().run()
    assert not app.exception and not app.error
    original = deepcopy(doc(app, 'short_term')['draft']['plans']['A'])
    app.button(key='pw_copy_b').click().run()
    app.button(key='edit_regional_policies_b_0').click().run()
    app.slider(key=key(app, 'compliance')).set_value(60.).run()
    project(app)
    project(app, 'short_term')
    assert app.slider(key=key(app, 'compliance')).value == 60.
    assert app.slider(key=key(app, 'hours')).value == (6, 21)
    assert app.slider(key=key(app, 'time_activity')).value == 70.
    assert app.session_state[calendar_key] == [str(start)]
    assert app.button(key='pw_calculate').disabled
    app.selectbox(key=key(app, 'kind')).set_value('사업장 일시 가동제한').run()
    app.date_input(key=key(app, 'end')).set_value(date(start.year - 1, 1, 1)).run()
    assert not app.exception and app.error
    assert app.button(key=key(app, 'submit')).disabled
    assert any('종료일' in error.value for error in app.error)
    assert doc(app, 'short_term')['draft']['plans']['A'] == original
    app.date_input(key=key(app, 'end')).set_value(start).run()
    assert app.session_state[calendar_key] == [str(start)]
    assert app.slider(key=key(app, 'hours')).value == (6, 21)
    assert app.slider(key=key(app, 'time_activity')).value == 70.
    app.button(key=key(app, 'weekdays')).click().run()
    app.button(key='calendar:' + calendar_key + '_none').click().run()
    app.button(key='calendar:' + calendar_key + '_day_' + str(start)).click().run()
    app.button(key=key(app, 'submit')).click().run()
    assert not app.exception and not app.error
    plans = doc(app, 'short_term')['draft']['plans']
    assert plans['A'] == original and len(plans['B']) == 1
    assert plans['B'][0]['policy_type'] == 'industrial_control'
    assert plans['B'][0]['target_group'] == ''
    assert plans['B'][0]['active_dates'] == (str(start),)
