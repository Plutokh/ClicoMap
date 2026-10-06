"""Fiscal EV costs, saved assumptions and their distinction from social welfare."""
import pytest
from examples.impact_demo import demo_inputs
from planning_support import doc
from clicomap.planning.ev_subsidies import default_profile, GAP_FIELD, cost_label
from clicomap.planning.activity_costs import region_defaults, validate_profile
from clicomap.planning.economics import empty_economics, compare_costs
from clicomap.planning.policy_actions import make_action
from clicomap.planning.service import evaluate_plan
from clicomap.planning.documents import dumps, parse_document, make_document
from clicomap.planning.impact_contract import empty_assessment
from clicomap.planning.representative import default_profile as health_profile


def case():
    d, inputs = demo_inputs()
    p = default_profile()
    p['regions']['11110'] = dict(region_defaults(0), vehicles=1000., sites=100.)
    d['decision_support']['economics'] = dict(empty_economics(), enabled=True, activity=p, discount_pct=10.)
    d['plans']['A'] = [make_action('ev_transition', 'persistent', ['11110'], '2024-01-01', '2025-12-31', 'NOx', 10.)]
    d['plans']['B'] = []
    d['assessment'] = dict(empty_assessment(), representative=health_profile())
    return d, p, inputs


def test_subsidies_paid_once_and_private_costs_excluded():
    d, p, _ = case()
    p['ev'].update(incremental_price=100., charger_price=100., annual_operating=100., annual_savings=100.)
    a = compare_costs(d)[0]
    assert a['gross_cost_pv'] == pytest.approx(100 * 8.4)
    assert a['savings_pv'] == 0
    assert [f['investment'] for f in a['cashflows']] == [840., 0.]
    assert a['items'][0]['quantity'] == 100
    assert a['items'][0]['chargers'] is None
    assert cost_label(a) == '전기차 지원 예산'
    p['ev_subsidy'].update(national=0., local=0.)
    assert compare_costs(d)[0]['total_cost'] == 0


def test_schedule_and_reference_pay_only_new_additions():
    d, p, _ = case()
    d['reference_mode'] = 'planned'
    d['plans']['reference'] = [dict(d['plans']['A'][0], reduction_pct=5.)]
    assert compare_costs(d)[0]['total_cost'] == pytest.approx(50 * 8.4)
    d['plans']['reference'] = []
    d['plans']['A'][0]['ramp_months'] = 24
    a = compare_costs(d)[0]
    assert sum(f['investment'] for f in a['cashflows']) == pytest.approx(840.)
    assert a['gross_cost_pv'] == pytest.approx(a['cashflows'][0]['investment'] + a['cashflows'][1]['investment'] / 1.1)
    d['plans']['A'][0].update(start_date='2023-01-01', ramp_months=0)
    assert compare_costs(d)[0]['total_cost'] == 0


def test_mixed_industry_and_subsidy_scope_and_inactive_policy():
    d, p, _ = case()
    industry = make_action('industrial_control', 'persistent', ['11110'], '2024-01-01', '2025-12-31', 'NOx', 20.)
    d['plans']['A'].append(industry)
    a = compare_costs(d)[0]
    assert a['total_cost'] == pytest.approx(840 + 3600 + 2*108)
    assert a['cost_perspective'] == 'mixed' and cost_label(a) == '선택 비용 합계'
    d['plans']['A'][0]['reduction_pct'] = 0
    assert compare_costs(d)[0]['cost_perspective'] == 'resource'
    d['plans']['A'][0].update(reduction_pct=10., targets=['11140'])
    assert compare_costs(d)[0]['cost_perspective'] == 'resource'


def test_legacy_purchase_mode_and_industry_results_stay_unchanged():
    from clicomap.planning.activity_costs import default_profile as v1
    d, p, _ = case()
    p['ev_subsidy']['basis'] = 'purchase_increment'
    upgraded = compare_costs(d)
    p.pop('ev_subsidy')
    p['version'] = 1
    assert compare_costs(d) == upgraded
    assert upgraded[0]['total_cost'] == pytest.approx(100*20.56+10*2)
    validate_profile(v1())


@pytest.mark.parametrize('change', [
    dict(national=-1.), dict(local=float('nan')), dict(national=True), dict(basis='invalid'),
    dict(source=''), dict(extra=1),
])
def test_invalid_subsidy_assumptions_are_rejected(change):
    p = default_profile()
    p['ev_subsidy'].update(change)
    with pytest.raises(ValueError):
        validate_profile(p)


def test_welfare_replay_exports_and_no_social_ranking(monkeypatch):
    from clicomap.dashboard.result_cards import card_values
    from clicomap.reporting.project_report import report_html
    from clicomap.reporting.impact import impact_csv
    d, p, inputs = case()
    d['plans']['B'] = [dict(d['plans']['A'][0], reduction_pct=20.)]
    r = evaluate_plan(d, inputs)
    assert r['impact']['ranking'] == 'not_assessed'
    for row in r['impact']['welfare']:
        assert row['net_benefit_pv_million_krw'] is None and row['benefit_cost_ratio'] is None
        assert row[GAP_FIELD] == pytest.approx(row['health_benefit_pv_million_krw'] - row['gross_cost_pv_million_krw'])
    a = card_values(r, 'A')
    assert a['net'] == pytest.approx(a['benefit'] - 840.)
    html = report_html(r, {})
    assert '국비 690만원 + 지방비 150만원' in html and '편익 − 선택 비용 (참고)' in html
    assert '<th>순편익</th>' not in html and '<th>B/C</th>' not in html
    assert GAP_FIELD in impact_csv(r).decode('utf-8-sig')
    saved = make_document(d, r)
    monkeypatch.setattr('clicomap.data_access.population.population_context', lambda _: pytest.fail('live data read'))
    assert dumps(parse_document(dumps(saved), inputs.codes, [])[0]) == dumps(saved)
    p['price_year'] = 2025
    assert not evaluate_plan(d, inputs)['impact']['welfare']


def test_ui_defaults_custom_amounts_basis_switch_and_recalculation(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='long_term_rp_input_mode').set_value('policy_action_v1').run()
    assert app.radio(key='pw_activity_ev_basis').value == 'subsidy'
    assert app.number_input(key='pw_activity_subsidy_national').value == 690.
    assert app.number_input(key='pw_activity_subsidy_local').value == 150.
    assert not any(w.key == 'pw_activity_ev_incremental_price' for w in app.number_input)
    app.number_input(key='pw_activity_11110_vehicles').set_value(1000.).run()
    app.number_input(key='pw_activity_subsidy_national').set_value(500.).run()
    app.number_input(key='pw_activity_subsidy_local').set_value(100.).run()
    app.number_input(key='long_term_rp_action_amount').set_value(10.).run()
    app.button(key='long_term_rp_submit').click().run()
    app.button(key='pw_run_scenario').click().run()
    assert not app.exception and not app.error
    from clicomap.dashboard.result_cards import card_values
    assert card_values(doc(app, 'long_term')['calculation'], 'A')['cost'] == 600.
    app.radio(key='pw_activity_ev_basis').set_value('purchase_increment').run()
    app.number_input(key='pw_activity_ev_incremental_price').set_value(12.).run()
    app.radio(key='pw_activity_ev_basis').set_value('subsidy').run()
    assert app.number_input(key='pw_activity_subsidy_national').value == 500.
    assert app.number_input(key='pw_activity_subsidy_local').value == 100.
    app.button(key='pw_run_scenario').click().run()
    assert card_values(doc(app, 'long_term')['calculation'], 'A')['cost'] == 600.
    assert not app.exception and not app.error
