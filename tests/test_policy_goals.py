"""Goal screening must not masquerade as policy efficacy or lose detailed inputs."""
from copy import deepcopy
from io import StringIO

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from planning_support import ROOT, doc, data
from clicomap.planning.documents import dumps, parse_document
from clicomap.planning.policy_goals import make_goal, validate_goal_overlap, GOAL_CONDITION, comparison_basis
from clicomap.scenarios.regional import PolicyScenario
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html
from clicomap.reporting.project_export import regional_results_csv, project_series_csv


def goal(**overrides):
    record = make_goal('industrial_control', 'persistent', ['11110'], '2026-01-01', '2028-12-31', 'NOx', 10.)
    return {**record, **overrides}


@pytest.mark.parametrize('overrides', [dict(eligible_fraction=.5), dict(efficiency=.7), dict(ramp_months=12),
    dict(excluded_fraction=.1), dict(pollutants=['NOx', 'SOx']), dict(active_dates=['2026-01-01']),
    dict(input_basis='verified')])
def test_goal_rejects_extra_factors_and_false_evidence(overrides):
    with pytest.raises(ValueError):
        PolicyScenario(**goal(**overrides)).validate(['11110'])


def test_goal_overlap_is_per_plan_sector_region_species_and_effective_period():
    original = goal(end_date='2026-12-31')
    for other in [goal(reduction_pct=20), goal(start_date='2027-01-01'),
                  goal(input_basis='detailed', eligible_fraction=.2)]:
        with pytest.raises(ValueError, match='겹칩니다'):
            validate_goal_overlap([original, other])
    for other in [goal(targets=['11140']), goal(pollutants=['SOx']), goal(policy_type='ev_transition')]:
        validate_goal_overlap([original, other])
    validate_goal_overlap([goal(effect_mode='temporary', end_date='2026-01-03'),
                           goal(effect_mode='temporary', start_date='2026-01-04')])


def select_goal(app, mode):
    app.radio(key='pw_mode').set_value(mode).run()
    app.radio(key=f'{mode}_rp_input_mode').set_value('emission_goal').run()


def test_first_visit_uses_small_action_form(app):
    fresh = AppTest.from_file(str(ROOT / 'clicomap/app.py'), default_timeout=90).run()
    assert not fresh.exception
    fresh.radio(key='view_mode').set_value('Scenario').run()
    assert fresh.radio(key='long_term_rp_input_mode').value == 'policy_action_v1'
    assert fresh.number_input(key='long_term_rp_action_amount').value == 0.
    assert not any(s.key == 'long_term_rp_coverage' for s in fresh.slider)
    assert fresh.button(key='long_term_rp_submit').disabled


@pytest.mark.parametrize('mode', ['long_term', 'short_term'])
def test_goal_add_copy_edit_calculate_save_and_reports(app, mode, tmp_path):
    select_goal(app, mode)
    key = lambda name: f'{mode}_rp_{name}'
    app.number_input(key=key('goal_reduction')).set_value(10.).run()
    assert app.button(key='pw_calculate').disabled
    app.button(key=key('submit')).click().run()
    assert not app.exception and not app.error
    assert app.number_input(key=key('goal_reduction')).value == 0.
    app.button(key='pw_copy_b').click().run()
    app.button(key='edit_regional_policies_b_0').click().run()
    assert app.radio(key=key('input_mode')).value == 'emission_goal'
    assert app.radio(key=key('input_mode')).disabled
    app.number_input(key=key('goal_reduction')).set_value(20.).run()
    app.button(key=key('submit')).click().run()
    app.button(key='pw_calculate').click().run()
    document = doc(app, mode)
    calculation = document['calculation']
    a, b = [r for r in calculation['records'] if r['region'] == document['draft']['region']]
    assert b['reduction_tonnes'] == pytest.approx(a['reduction_tonnes'] * 2)
    assert a['reduction_tonnes'] > 0 and a['delta_pm25'] is None
    assert a['policy_effect_validated'] is False
    assert GOAL_CONDITION in calculation['conditions']
    assert document['draft']['plans']['A'][0]['reduction_pct'] == 10.
    assert '목표 달성 가정' in report_html(calculation, {})
    assert GOAL_CONDITION in detailed_report_html(calculation, {})
    for export in (regional_results_csv(calculation, {}), project_series_csv(calculation)):
        frame = pd.read_csv(StringIO(export.decode('utf-8-sig')))
        assert set(frame.comparison_basis) == {'목표 달성 가정 포함'}
    restored, _ = parse_document(dumps(document), data.load_geography().sgg_code.tolist(), [])
    assert dumps(restored) == dumps(document)
    assert not any('연말 대체 비율' in str(df.value) for df in app.dataframe)
    assert not next(w for w in app.get('download_button') if w.key == 'pw_save').proto.disabled
    if mode == 'short_term':
        from clicomap.planning.contracts import PlanningInputs
        from clicomap.planning.daily_export import export_daily_csv
        geo, capss, edges, weather = data.load_inputs()
        inputs = PlanningInputs(tuple(geo.sgg_code), calculation['versions'], capss, edges, weather)
        path = tmp_path / 'goals.csv'
        export_daily_csv(calculation, inputs, path, {})
        daily = pd.read_csv(path, dtype={'region': str})
        assert set(daily.comparison_basis) == {'목표 달성 가정 포함'}
        assert daily.loc[daily.region.eq(document['draft']['region']) & daily.plan.eq('A'), 'reduction_tonnes'].sum() == pytest.approx(a['reduction_tonnes'])


def test_goal_overlap_error_and_cancel_do_not_change_a(app):
    select_goal(app, 'long_term')
    app.number_input(key='long_term_rp_goal_reduction').set_value(10.).run()
    app.button(key='long_term_rp_submit').click().run()
    before = deepcopy(doc(app, 'long_term')['draft']['plans'])
    app.number_input(key='long_term_rp_goal_reduction').set_value(20.).run()
    app.button(key='long_term_rp_submit').click().run()
    assert any('겹칩니다' in e.value for e in app.error)
    assert doc(app, 'long_term')['draft']['plans'] == before
    app.button(key='pw_clear_pending').click().run()
    app.button(key='edit_regional_policies_0').click().run()
    app.number_input(key='long_term_rp_goal_reduction').set_value(40.).run()
    app.button(key='long_term_rp_cancel').click().run()
    assert not app.button(key='pw_calculate').disabled
    assert doc(app, 'long_term')['draft']['plans'] == before


def test_switching_input_modes_preserves_detailed_assumptions(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.slider(key='long_term_rp_reduction').set_value(25.)
    app.slider(key='long_term_rp_coverage').set_value(40.)
    app.slider(key='long_term_rp_efficiency').set_value(80.).run()
    app.radio(key='long_term_rp_input_mode').set_value('emission_goal').run()
    app.radio(key='long_term_rp_input_mode').set_value('detailed').run()
    assert app.slider(key='long_term_rp_coverage').value == 40.
    assert app.slider(key='long_term_rp_efficiency').value == 80.
    app.button(key='long_term_rp_submit').click().run()
    record = deepcopy(doc(app, 'long_term')['draft']['plans']['A'][0])
    app.radio(key='long_term_rp_input_mode').set_value('emission_goal').run()
    app.button(key='edit_regional_policies_0').click().run()
    assert app.radio(key='long_term_rp_input_mode').value == 'detailed'
    app.button(key='long_term_rp_submit').click().run()
    assert doc(app, 'long_term')['draft']['plans']['A'][0] == record


def test_only_active_reference_and_alternatives_affect_basis():
    draft = {'reference_mode': 'none', 'b_enabled': False, 'plans': {'reference': [goal()], 'A': [], 'B': [goal()]}}
    assert comparison_basis(draft) == '세부 가정 기반'
    draft['reference_mode'] = 'planned'
    assert comparison_basis(draft, 'A') == '목표 달성 가정 포함'
