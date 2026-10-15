"""Conditional defaults: independent arithmetic, saved replay and real UI journeys."""
from copy import deepcopy
import math

import pytest

from examples.impact_demo import demo_inputs
from planning_support import doc, data
from clicomap.planning.documents import dumps, make_document, parse_document
from clicomap.planning.economics import empty_economics, compare_costs
from clicomap.planning.impact_contract import empty_assessment, validate_assessment
from clicomap.planning.representative import default_profile, default_cost_profile, NOTICE
from clicomap.planning.service import evaluate_plan
from clicomap.reporting.impact import impact_csv
from clicomap.reporting.project_report import report_html


def reference_case():
    draft, inputs = demo_inputs()
    draft['assessment'] = {**empty_assessment(), 'representative': default_profile()}
    costs = empty_economics()
    costs.update(enabled=True, representative=default_cost_profile())
    draft['decision_support']['economics'] = costs
    return draft, inputs


def test_reference_arithmetic_scope_replay_and_export(monkeypatch):
    draft, inputs = reference_case()
    result = evaluate_plan(draft, inputs)
    impact = result['impact']
    assert [s['status'] for s in impact['stages']] == ['calculated'] * 4
    assert {r['region'] for r in impact['concentration']} == {'11110'}
    a = next(r for r in impact['concentration'] if r['plan'] == 'A')
    assert a['delta_pm25'] == pytest.approx(-.02)
    beta = math.log(1.023) / 10
    avoided = 211.5 * (1 - math.exp(-beta * .02))
    assert next(r for r in impact['health_totals'] if r['plan'] == 'A')['avoided_cases'] == pytest.approx(avoided)
    costs = compare_costs(draft, result)[0]
    assert costs['amounts'] == pytest.approx(dict(investment=200., operating=20., savings=0., disruption=0.))
    assert costs['net_cost'] == pytest.approx(240.)
    welfare = next(r for r in impact['welfare'] if r['plan'] == 'A')
    assert welfare['net_benefit_pv_million_krw'] == pytest.approx(avoided * 2 * (700 * 114.18 / 94.861) - 240)
    assert NOTICE in report_html(result, {})
    assert NOTICE in impact_csv(result).decode('utf-8-sig')
    assert not impact['policy_effect_validated']
    saved = make_document(draft, result)
    # Reopening relies on saved coefficients, never the current catalog.
    monkeypatch.setattr('clicomap.planning.representative.default_profile', lambda: pytest.fail('unexpected source read'))
    assert parse_document(dumps(saved), inputs.codes, [])[0] == saved


def test_partial_manual_cost_override_zero_and_price_year():
    draft, inputs = reference_case()
    costs = draft['decision_support']['economics']
    costs['plans']['A'].update(investment=7., operating=0.)
    result = evaluate_plan(draft, inputs)
    assert compare_costs(draft, result)[0]['net_cost'] == 7.
    costs['representative']['price_year'] = 2025
    result = evaluate_plan(draft, inputs)
    assert not result['impact']['welfare']
    assert '가격' in result['impact']['stages'][-1]['reason']


def test_missing_unaffected_inventory_does_not_hide_known_delta():
    import pandas as pd
    draft, inputs = reference_case()
    missing = inputs.capss.iloc[:1].assign(sector='유기용제 사용', nox_tpy=float('nan'))
    from dataclasses import replace
    inputs = replace(inputs, capss=pd.concat([inputs.capss, missing], ignore_index=True))
    result = evaluate_plan(draft, inputs)
    local = next(r for r in result['records'] if r['region'] == draft['region'])
    assert local['reference_emission_tonnes'] is None
    assert local['reduction_tonnes'] > 0
    assert result['impact']['welfare']
    assert result['impact']['concentration'][0]['delta_pm25'] == pytest.approx(-.02)


@pytest.mark.parametrize('field,value', [('population', float('nan')), ('beta', True), ('full_reduction_pm25', 21.)])
def test_invalid_defaults_rejected(field, value):
    draft, _ = reference_case()
    draft['assessment']['representative'][field] = value
    with pytest.raises(ValueError):
        validate_assessment(draft['assessment'])


def test_identical_scenarios_have_identical_results_and_zero_has_no_effect():
    draft, inputs = reference_case()
    draft['plans']['B'] = deepcopy(draft['plans']['A'])
    result = evaluate_plan(draft, inputs)
    values = {p: [r['avoided_cases'] for r in result['impact']['health_totals'] if r['plan'] == p] for p in ('A', 'B')}
    assert values['A'] == values['B']
    draft['plans']['A'] = draft['plans']['B'] = []
    result = evaluate_plan(draft, inputs)
    assert all(r['avoided_cases'] == 0 for r in result['impact']['health_totals'])
    assert all(r['net_cost'] == 0 for r in compare_costs(draft, result))


@pytest.mark.parametrize('mode', ['long_term', 'short_term'])
def test_scenarios_only_direct_ab_and_editable_defaults(app, mode):
    app.radio(key='pw_mode').set_value(mode).run()
    if mode == 'long_term':
        app.radio(key='pw_cost_method').set_value('legacy').run()
        app.checkbox(key='pw_cost_auto').check().run()
    app.radio(key=f'{mode}_rp_input_mode').set_value('emission_goal').run()
    app.number_input(key=f'{mode}_rp_goal_reduction').set_value(10.).run()
    # Each alternative has its own unsaved inputs; selecting B enables it.
    app.button(key='pw_select_B').click().run()
    assert app.toggle(key='pw_b_enabled').value
    assert app.number_input(key=f'{mode}_rp_goal_reduction').value == 0.
    app.number_input(key=f'{mode}_rp_goal_reduction').set_value(10.).run()
    app.button(key=f'{mode}_rp_submit').click().run()
    app.button(key='pw_select_A').click().run()
    app.number_input(key=f'{mode}_rp_goal_reduction').set_value(20.).run()
    app.button(key=f'{mode}_rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    saved = deepcopy(doc(app, mode))
    assert saved['draft']['plans']['B'][0]['reduction_pct'] == 10.
    assert all(r['complete'] for r in compare_costs(saved['draft'], saved['calculation']))
    impact = saved['calculation']['impact']
    assert impact['concentration'] and impact['exposure_totals']
    assert bool(impact['welfare']) == (mode == 'long_term')
    if mode == 'short_term':
        assert not impact['health'] and impact['stages'][2]['status'] == 'unsupported'
    app.number_input(key='pw_rep_full_reduction_pm25').set_value(2.).run()
    assert next(e for e in app.get('download_button') if e.key == 'pw_report').disabled
    app.button(key='pw_calculate').click().run()
    changed = doc(app, mode)
    assert changed['calculation']['impact']['concentration'][0]['delta_pm25'] == pytest.approx(2 * impact['concentration'][0]['delta_pm25'])
    assert dumps(parse_document(dumps(changed), data.load_geography().sgg_code.tolist(), [])[0]) == dumps(changed)
    app.button(key='edit_regional_policies_0').click().run()
    assert app.button(key='pw_select_B').disabled


def test_external_evidence_survives_switch_to_reference(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_impact_method').set_value('external').run()
    external = deepcopy(doc(app, 'long_term')['draft']['assessment'])
    app.radio(key='pw_impact_method').set_value('representative').run()
    app.number_input(key='pw_rep_population').set_value(12000.).run()
    app.radio(key='pw_impact_method').set_value('external').run()
    assert doc(app, 'long_term')['draft']['assessment'] == external
    app.radio(key='pw_impact_method').set_value('representative').run()
    assert app.number_input(key='pw_rep_population').value == 12000.


def test_opt_out_survives_mode_switch_and_cost_unit_edits_survive_toggle(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_cost_method').set_value('legacy').run()
    app.checkbox(key='pw_cost_auto').check().run()
    app.number_input(key='pw_rep_cost_operating_per_tonne').set_value(3.).run()
    app.checkbox(key='pw_cost_auto').uncheck().run()
    app.run()
    app.checkbox(key='pw_cost_auto').check().run()
    assert app.number_input(key='pw_rep_cost_operating_per_tonne').value == 3.
    app.checkbox(key='pw_impact_enabled').uncheck().run()
    app.checkbox(key='pw_ds_cost_enabled').uncheck().run()
    app.radio(key='pw_mode').set_value('short_term').run()
    app.radio(key='pw_mode').set_value('long_term').run()
    assert not app.checkbox(key='pw_impact_enabled').value
    assert not app.checkbox(key='pw_ds_cost_enabled').value
