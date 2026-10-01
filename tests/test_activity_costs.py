"""Physical cost arithmetic, independent schedules, replay and UI input journeys."""
from copy import deepcopy
from datetime import date, timedelta
import json
import pytest
from examples.impact_demo import demo_inputs
from planning_support import doc
from clicomap.planning.activity_costs import default_profile, region_defaults, validate_profile
from clicomap.planning.economics import compare_costs, empty_economics, validate_support
from clicomap.planning.policy_actions import make_action
from clicomap.planning.service import evaluate_plan
from clicomap.planning.documents import make_document, dumps, parse_document
from clicomap.planning.impact_contract import empty_assessment
from clicomap.planning.representative import default_profile as health_profile


def case(kind='ev_transition', amount=10.):
    d, inputs = demo_inputs()
    p = default_profile()
    p['regions']['11110'] = dict(region_defaults(0), vehicles=1000., sites=100.)
    c = dict(empty_economics(), enabled=True, activity=p, discount_pct=10.)
    d['decision_support']['economics'] = c
    d['plans']['A'] = [make_action(kind, 'persistent', ['11110'], '2024-01-01', '2025-12-31', 'NOx', amount)]
    d['plans']['B'] = []
    return d, c, inputs


def test_ev_counts_chargers_cost_and_separate_savings():
    d, c, _ = case(amount=10.1)
    c['activity']['ev'].update(annual_operating=.2, annual_savings=.5)
    a = compare_costs(d)[0]
    assert a['items'][0]['quantity'] == 101
    assert a['items'][0]['chargers'] == 11
    capital = 101*20.56 + 11*2
    assert a['cashflows'][0]['investment'] == pytest.approx(capital)
    assert a['cashflows'][1]['investment'] == 0
    assert a['gross_cost_pv'] == pytest.approx(capital + 20.2/1.1 + 20.2/1.1**2)
    assert a['savings_pv'] == pytest.approx(50.5/1.1 + 50.5/1.1**2)
    assert a['present_cost'] == pytest.approx(a['gross_cost_pv']-a['savings_pv'])
    assert compare_costs(d)[1]['total_cost'] == 0


def test_industry_scale_unit_price_installation_and_maintenance():
    d, c, _ = case('industrial_control', 20.)
    c['activity']['industry']['units_per_site'] = 2.
    a = compare_costs(d)[0]
    # 100 sites * 20% * 2 units * 500 m3/min * .3 million * 1.2.
    assert a['items'][0]['quantity'] == 40
    assert a['items'][0]['capacity'] == 20000
    assert a['cashflows'][0]['investment'] == 7200
    assert a['cashflows'][0]['operating'] == 216
    assert a['total_cost'] == 7632
    d['plans']['A'][0]['efficiency'] = .01
    assert compare_costs(d)[0] == a  # The equipment still has to be installed.
    d['plans']['A'][0]['eligible_fraction'] = .5
    assert compare_costs(d)[0]['total_cost'] == 3816


def test_lag_ramp_annual_discount_matches_daily_policy_schedule():
    from clicomap.scenarios.policy_schedule import deployment_fraction
    from clicomap.scenarios.regional import PolicyScenario
    d, c, _ = case()
    c['activity']['ev'].update(charger_price=0., annual_operating=1.)
    d['plans']['A'][0].update(implementation_lag_months=6, ramp_months=12)
    p = PolicyScenario(**d['plans']['A'][0])
    a = compare_costs(d)[0]
    previous, gross = 0., 0.
    for offset, year in enumerate((2024, 2025)):
        day, last = date(year, 1, 1), date(year, 12, 31)
        quantities = []
        while day <= last:
            quantities.append(100 * deployment_fraction(p, day))
            day += timedelta(days=1)
        investment = (quantities[-1]-previous)*20.56
        operating = sum(quantities)/len(quantities)
        f = a['cashflows'][offset]
        assert f['investment'] == pytest.approx(investment)
        assert f['operating'] == pytest.approx(operating)
        gross += investment/1.1**offset + operating/1.1**(offset+1)
        previous = quantities[-1]
    assert a['gross_cost_pv'] == pytest.approx(gross)


def test_existing_assets_reference_subtraction_and_selected_region_scope():
    d, c, _ = case()
    d['plans']['A'][0].update(start_date='2023-01-01')
    c['activity']['ev']['annual_operating'] = 1.
    a = compare_costs(d)[0]
    assert a['cashflows'][0]['investment'] == 0
    assert a['total_cost'] == 200
    d['reference_mode'] = 'planned'
    d['plans']['reference'] = deepcopy(d['plans']['A'])
    assert compare_costs(d)[0]['present_cost'] == 0
    assert compare_costs(d)[1]['present_cost'] == pytest.approx(-100/1.1-100/1.1**2)
    d['plans']['A'].append(make_action('ev_transition', 'persistent', ['11140'], '2024-01-01', '2025-12-31', 'NOx', 50.))
    assert compare_costs(d)[0]['present_cost'] == 0


def test_goal_cannot_be_interpreted_as_installed_share_and_manual_zero_override():
    d, c, _ = case()
    d['plans']['A'][0]['input_basis'] = 'emission_goal'
    assert not compare_costs(d)[0]['complete']
    c['plans']['A'] = dict(investment=12., operating=0., savings=0., disruption=0.)
    assert compare_costs(d)[0]['present_cost'] == 12
    d['plans']['A'][0]['input_basis'] = 'policy_action_v1'
    c['plans']['A'] = dict(investment=0., operating=None, savings=None, disruption=None)
    assert compare_costs(d)[0]['total_cost'] == 0


def test_legacy_industrial_reduction_is_not_an_installation_share():
    d, c, _ = case('industrial_control')
    d['plans']['A'][0]['input_basis'] = 'detailed'
    assert not compare_costs(d)[0]['complete']


def test_same_assets_across_pollutants_are_not_double_charged():
    d, c, _ = case()
    d['plans']['A'].append(dict(d['plans']['A'][0], pollutants=['SOx']))
    assert not compare_costs(d)[0]['complete']


def test_missing_stock_disabled_short_term_and_zero_policy():
    d, c, _ = case()
    c['activity']['regions'] = {}
    assert not compare_costs(d)[0]['complete']
    d['plans']['A'][0]['reduction_pct'] = 0
    assert compare_costs(d)[0]['total_cost'] == 0
    d['project_kind'] = 'short_term'
    assert not compare_costs(d)[0]['complete']
    c['enabled'] = False
    assert compare_costs(d) == []


@pytest.mark.parametrize('mutation', [
    lambda p: p['regions'].update({'11110': None}),
    lambda p: p['regions'].update({'invalid': region_defaults(10)}),
    lambda p: p['ev'].update(vehicles_per_charger=0),
    lambda p: p['ev'].update(incremental_price=True),
    lambda p: p['industry'].update(price_per_capacity=float('nan')),
    lambda p: p['industry'].update(equipment=''),
    lambda p: p.update(price_year='2024'),
])
def test_invalid_profile_rejected(mutation):
    p = default_profile()
    mutation(p)
    with pytest.raises(ValueError):
        validate_profile(p)


def test_conflicting_methods_rejected():
    from clicomap.planning.representative import default_cost_profile
    d, c, _ = case()
    c['representative'] = default_cost_profile()
    with pytest.raises(ValueError):
        validate_support(d['decision_support'])


def test_saved_replay_welfare_html_and_fallback_cards(monkeypatch):
    from clicomap.reporting.project_report import report_html
    from clicomap.dashboard.result_cards import card_values
    d, c, inputs = case()
    c['activity']['ev']['annual_savings'] = .2
    d['assessment'] = dict(empty_assessment(), representative=health_profile())
    r = evaluate_plan(d, inputs)
    a = compare_costs(d)[0]
    card = card_values(r, 'A')
    assert card['cost'] == a['gross_cost_pv']
    assert card['savings'] == a['savings_pv']
    assert card['net'] == card['benefit']-card['cost']
    text = report_html(r, {})
    assert '20.56백만원' in text and '전환 대수' in text and '충전기 10기' in text
    saved = make_document(d, r)
    monkeypatch.setattr('clicomap.data_access.population.population_context', lambda _: pytest.fail('live regional data read'))
    assert dumps(parse_document(dumps(saved), inputs.codes, [])[0]) == dumps(saved)
    c['activity']['price_year'] = 2025
    r = evaluate_plan(d, inputs)
    assert not r['impact']['welfare']
    card = card_values(r, 'A')
    assert card['cost'] == a['gross_cost_pv'] and card['savings'] == a['savings_pv']
    assert card['net'] is None


def test_report_escapes_custom_equipment_and_source():
    from clicomap.reporting.activity_costs import breakdown_html
    d, c, _ = case('industrial_control')
    c['activity']['industry'].update(equipment='<script>x</script>', source='<b>untrusted</b>')
    html = breakdown_html(d, compare_costs(d))
    assert '<script>' not in html and '&lt;script&gt;' in html and '&lt;b&gt;' in html


def test_ui_quantity_price_region_and_method_survive(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    assert app.radio(key='pw_cost_method').value == 'activity'
    app.radio(key='pw_activity_ev_basis').set_value('purchase_increment').run()
    app.number_input(key='pw_activity_11110_vehicles').set_value(1000.).run()
    app.number_input(key='pw_activity_ev_incremental_price').set_value(12.).run()
    app.selectbox(key='pw_region').set_value('11140').run()
    assert app.number_input(key='pw_activity_11140_vehicles').value != 1000
    app.selectbox(key='pw_region').set_value('11110').run()
    assert app.number_input(key='pw_activity_11110_vehicles').value == 1000
    app.radio(key='pw_cost_method').set_value('legacy').run()
    app.radio(key='pw_cost_method').set_value('activity').run()
    assert app.number_input(key='pw_activity_ev_incremental_price').value == 12
    assert not app.exception
    assert doc(app, 'long_term')['draft']['decision_support']['economics']['activity']['regions']['11110']['vehicles'] == 1000
