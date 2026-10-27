"""Compound packages must retain independent schedules and replayable inputs."""
from copy import deepcopy
from datetime import date, timedelta

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from planning_support import data, doc
from clicomap.dashboard.policy_packages import schedule_cells
from clicomap.dashboard.schedule_picker import date_options
from clicomap.planning.documents import dumps, parse_document, is_stale
from clicomap.planning.drafts import new_draft
from clicomap.planning.policy_actions import make_action


def short_action(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.radio(key='short_term_rp_input_mode').set_value('policy_action_v1').run()
    return app


def select_days(app, indices):
    key = 'short_term_rp_action_dates'
    options = list(app.session_state[key + '_options'])
    app.button(key='calendar:' + key + '_none').click().run()
    for i in indices:
        month_key = key + '_month'
        if app.session_state[month_key] != options[i][:7]:
            app.selectbox(key=month_key).set_value(options[i][:7]).run()
        app.button(key='calendar:' + key + '_day_' + options[i]).click().run()
    return [options[i] for i in indices]


def test_two_sectors_independent_days_copy_edit_and_saved_calculation(app, monkeypatch):
    geo, capss, edges, weather = data.load_inputs()
    road = capss[capss.sector.eq('도로이동오염원')]
    base = capss.loc[~capss.sector.isin(['에너지산업 연소', '생산공정'])]
    complete = pd.concat([base, road.assign(sector='에너지산업 연소'),
                          road.assign(sector='생산공정')], ignore_index=True)
    monkeypatch.setattr(data, 'load_inputs', lambda: (geo, complete, edges, weather))
    short_action(app)
    app.number_input(key='short_term_rp_action_amount').set_value(20.).run()
    vehicle_days = select_days(app, (0, 2, 5))
    app.button(key='short_term_rp_submit').click().run()
    app.selectbox(key='short_term_rp_kind').set_value('사업장 일시 가동제한').run()
    app.number_input(key='short_term_rp_action_amount').set_value(20.).run()
    industry_days = select_days(app, (1, 2))
    assert not app.button(key='short_term_rp_submit').disabled
    app.button(key='short_term_rp_submit').click().run()
    a = deepcopy(doc(app, 'short_term')['draft']['plans']['A'])
    assert [list(row['active_dates']) for row in a] == [vehicle_days, industry_days]
    assert len(a) == 2
    app.button(key='copy_regional_policies_0').click().run()
    app.button(key='copy_regional_policies_1').click().run()
    assert app.session_state['pw_b_enabled']
    assert doc(app, 'short_term')['draft']['plans']['B'] == a
    app.button(key='copy_regional_policies_0').click().run()
    assert any('같은 정책' in warning.value for warning in app.warning)
    assert doc(app, 'short_term')['draft']['plans']['B'] == a
    app.button(key='edit_regional_policies_b_0').click().run()
    assert list(app.session_state['short_term_rp_action_dates']) == vehicle_days
    app.number_input(key='short_term_rp_action_amount').set_value(40.).run()
    app.button(key='short_term_rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception and not app.error
    c = doc(app, 'short_term')['calculation']
    local = {r['plan']: r for r in c['records'] if r['region'] == c['input']['region']}
    assert local['A']['reduction_tonnes'] == pytest.approx(100 / 365 * .1 * 3 + 300 / 365 * .2 * 2)
    assert local['B']['reduction_tonnes'] == pytest.approx(100 / 365 * .2 * 3 + 300 / 365 * .2 * 2)
    saved = dumps(doc(app, 'short_term'))
    reopened, _ = parse_document(saved, geo.sgg_code.tolist(), [])
    assert dumps(reopened) == saved
    _, _, cells = schedule_cells(reopened['draft'], reopened['draft']['plans']['A'])
    assert cells == [[True, False, True, False, False, True, False],
                     [False, True, True, False, False, False, False]]
    app.button(key='edit_regional_policies_1').click().run()
    app.number_input(key='short_term_rp_action_amount').set_value(30.).run()
    app.button(key='short_term_rp_submit').click().run()
    changed = doc(app, 'short_term')
    assert is_stale(changed['calculation'], changed['draft'], c['versions'])


def test_empty_selection_is_not_all_and_unsaved_dates_survive_mode_switch(app):
    short_action(app)
    app.number_input(key='short_term_rp_action_amount').set_value(20.).run()
    selected = select_days(app, (1, 3))
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_mode').set_value('short_term').run()
    assert list(app.session_state['short_term_rp_action_dates']) == selected
    assert app.number_input(key='short_term_rp_action_amount').value == 20.
    app.button(key='calendar:short_term_rp_action_dates_none').click().run()
    assert app.session_state['short_term_rp_action_dates'] == []
    assert app.button(key='short_term_rp_submit').disabled
    assert app.button(key='pw_calculate').disabled
    assert not doc(app, 'short_term')['draft']['plans']['A']


def test_period_presets_and_incomplete_range_preserve_last_valid_draft(app):
    short_action(app)
    start = app.date_input(key='pw_start_date').value
    for count in (14, 30, 7):
        app.button(key=f'pw_period_{count}').click().run()
        assert doc(app, 'short_term')['draft']['end'] == (start + timedelta(days=count-1)).isoformat()
    before = deepcopy(doc(app, 'short_term')['draft'])
    app.date_input(key='pw_period_range').set_value((start,)).run()
    assert not app.exception
    assert app.button(key='pw_calculate').disabled
    assert doc(app, 'short_term')['draft']['end'] == before['end']
    app.date_input(key='pw_period_range').set_value((start, start + timedelta(days=5))).run()
    assert not app.exception
    assert doc(app, 'short_term')['draft']['end'] == (start + timedelta(days=5)).isoformat()


def test_simple_edit_preserves_imported_hours_exclusions_and_notes(app):
    short_action(app)
    draft = deepcopy(doc(app, 'short_term')['draft'])
    spec = make_action('vehicle_restriction', 'temporary', [draft['region']],
                       draft['start'], draft['end'], 'NOx', 20.)
    spec.update(daily_start_hour=8, daily_end_hour=18, time_activity_fraction=.6,
                excluded_fraction=.1, target_group='자료에 기록된 대상', assumption_note='실제 시행 가정',
                active_dates=[draft['start']])
    app.session_state['regional_policies'] = [spec]
    app.run()
    app.button(key='edit_regional_policies_0').click().run()
    app.number_input(key='short_term_rp_action_amount').set_value(30.).run()
    app.button(key='short_term_rp_submit').click().run()
    result = doc(app, 'short_term')['draft']['plans']['A'][0]
    for key in ('daily_start_hour', 'daily_end_hour', 'time_activity_fraction',
                'excluded_fraction', 'target_group', 'assumption_note'):
        assert result[key] == spec[key]
    assert list(result['active_dates']) == spec['active_dates']
    assert result['reduction_pct'] == 30.


def test_conflicting_copy_leaves_destination_and_unsaved_input_untouched(app):
    short_action(app)
    draft = doc(app, 'short_term')['draft']
    source = make_action('vehicle_restriction', 'temporary', [draft['region']],
                         draft['start'], draft['end'], 'NOx', 20.)
    destination = dict(deepcopy(source), reduction_pct=40.)
    app.session_state['regional_policies'] = [source]
    app.session_state['regional_policies_b'] = [destination]
    app.run()
    app.number_input(key='short_term_rp_action_amount').set_value(25.).run()
    selected = select_days(app, (0, 2))
    app.button(key='copy_regional_policies_0').click().run()
    assert not app.exception
    assert any('겹칩니다' in warning.value for warning in app.warning)
    assert doc(app, 'short_term')['draft']['plans']['B'] == [destination]
    assert not app.session_state['pw_b_enabled']
    assert app.number_input(key='short_term_rp_action_amount').value == 25.
    assert list(app.session_state['short_term_rp_action_dates']) == selected


def test_calendar_month_switch_presets_and_range_change_preserve_selection():
    app = AppTest.from_string('''
from datetime import date
import streamlit as st
from clicomap.dashboard.schedule_picker import date_options, day_calendar
end = st.date_input('end', date(2027, 1, 3), key='end')
day_calendar('시행일', date_options(date(2026, 12, 28), end), 'days')
''').run()
    app.button(key='calendar:days_weekdays').click().run()
    selected = list(app.session_state['days'])
    assert selected == ['2026-12-28', '2026-12-29', '2026-12-30', '2026-12-31', '2027-01-01']
    app.selectbox(key='days_month').set_value('2027-01').run()
    assert list(app.session_state['days']) == selected
    app.button(key='calendar:days_day_2027-01-02').click().run()
    assert app.session_state['days'] == selected + ['2027-01-02']
    app.date_input(key='end').set_value(date(2027, 1, 1)).run()
    assert app.session_state['days'] == selected
    app.button(key='calendar:days_none').click().run()
    app.date_input(key='end').set_value(date(2027, 1, 4)).run()
    assert app.session_state['days'] == []
    app.button(key='calendar:days_all').click().run()
    app.date_input(key='end').set_value(date(2027, 1, 5)).run()
    assert len(app.session_state['days']) == 9
    assert not app.exception


def test_schedule_shows_persistent_operation_after_deployment_and_temporary_days():
    draft = new_draft('emissions', '11110', project_kind='long_term')
    draft.update(year=2026, end_year=2028)
    ev = make_action('ev_transition', 'persistent', ['11110'], '2024-01-01', '2024-12-31', 'NOx', 20.)
    temporary = make_action('industrial_control', 'temporary', ['11110'], '2026-01-01', '2027-12-31', 'NOx', 0.)
    temporary['active_dates'] = ['2027-01-01']
    daily, points, cells = schedule_cells(draft, [ev, temporary])
    assert not daily and points == [2026, 2027, 2028]
    assert cells == [[True, True, True], [False, True, False]]


def test_calendar_rejects_unbounded_or_invalid_date_options():
    assert date_options(None, date(2026, 1, 1)) == []
    assert date_options(date(2026, 2, 1), date(2026, 1, 1)) == []
    assert len(date_options(date(2024, 1, 1), date(2024, 12, 31))) == 366
    assert date_options(date(2024, 1, 1), date(2025, 1, 1)) == []
