import pytest
from streamlit.testing.v1 import AppTest
from planning_support import ROOT, doc
from clicomap.planning.policy_actions import make_action, missing_baseline
from clicomap.scenarios.regional import PolicyScenario
from clicomap.planning.representative import default_profile, validate_profile
from clicomap.data_access.population import population_context, population_table, with_regional_population
from clicomap.dashboard.result_cards import card_values


def test_action_percentages_are_implementation_not_net_emission_goals():
    def policy(kind, effect, amount):
        p = PolicyScenario(**make_action(kind, effect, ['11110'], '2026-01-01', '2026-12-31', 'NOx', amount))
        p.validate(['11110'])
        return p
    assert policy('ev_transition', 'persistent', 20).fraction('2026-01-01') == pytest.approx(.2)
    assert policy('industrial_control', 'persistent', 20).fraction('2026-01-01') == pytest.approx(.14)
    assert policy('vehicle_restriction', 'temporary', 20).fraction('2026-01-01') == pytest.approx(.1)
    assert policy('industrial_control', 'temporary', 20).fraction('2026-01-01') == pytest.approx(.2)


def test_population_snapshot_coverage_age_and_density():
    assert len(population_table()) == 250
    row = population_context('11110')
    assert row['total'] == 138336
    assert row['age65'] == 29574
    assert row['density_per_km2'] == pytest.approx(row['total']/row['area_km2'], abs=.02)
    assert population_context('47720')['total'] > 0
    assert population_context('42110')['total'] > 0
    assert population_context('45111')['total'] > 0
    assert population_context('00000') is None


def test_incomplete_industrial_rows_and_duplicate_actions_are_rejected():
    import pandas as pd
    from clicomap.planning.policy_goals import validate_goal_overlap
    table = pd.DataFrame([dict(year=2023, sgg_code='11110', sector='제조업 연소', nox_tpy=10.)])
    assert missing_baseline(table, ['11110'], 2023, 'industrial_control', 'NOx')
    a = make_action('ev_transition', 'persistent', ['11110'], '2026-01-01', '2028-12-31', 'NOx', 10.)
    b = dict(a, reduction_pct=20.)
    with pytest.raises(ValueError, match='겹칩니다'):
        validate_goal_overlap([a, b])


def test_population_profile_is_replayable_and_validates_source_count():
    original = default_profile()
    p = with_regional_population(original, '11110')
    assert original['population'] == 100000
    validate_profile(p)
    p['population'] = 5.
    with pytest.raises(ValueError, match='지역 인구'):
        validate_profile(p)
    p['population_context']['mode'] = 'manual'
    validate_profile(p)


def test_cards_keep_health_savings_and_gross_cost_separate():
    calculation = {'input': {}, 'impact': {'welfare': [dict(plan='A', case='central',
        gross_cost_pv_million_krw=100, health_benefit_pv_million_krw=60,
        savings_pv_million_krw=20, net_benefit_pv_million_krw=-20)]}}
    assert card_values(calculation, 'A') == dict(cost=100, health=60, savings=20, benefit=80, net=-20)


def test_action_add_copy_edit_and_calculate_with_region_population(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='long_term_rp_input_mode').set_value('policy_action_v1').run()
    assert not app.exception
    assert app.number_input(key='long_term_rp_action_amount').value == 0
    app.number_input(key='long_term_rp_action_amount').set_value(10.).run()
    assert app.button(key='pw_run_scenario').disabled
    app.button(key='long_term_rp_submit').click().run()
    assert not app.exception and not app.error
    app.button(key='pw_copy_b').click().run()
    app.button(key='edit_regional_policies_b_0').click().run()
    app.number_input(key='long_term_rp_action_amount').set_value(20.).run()
    app.button(key='long_term_rp_submit').click().run()
    app.button(key='pw_run_scenario').click().run()
    assert not app.exception and not app.error
    c = doc(app, 'long_term')['calculation']
    assert c['input']['plans']['A'][0]['input_basis'] == 'policy_action_v1'
    a, b = card_values(c, 'A'), card_values(c, 'B')
    import math
    p = c['input']['decision_support']['economics']['activity']
    vehicles = p['regions'][c['input']['region']]['vehicles']
    for value, share in ((a, .1), (b, .2)):
        assert value['cost'] == pytest.approx(vehicles * share * 20.56 + math.ceil(vehicles * share / 10) * 2)
    assert a['net'] == pytest.approx(a['benefit'] - a['cost'])
    assert c['input']['assessment']['representative']['population'] == 29574
    from clicomap.planning.documents import dumps, parse_document
    from clicomap.dashboard.planning_data import load_geography
    restored, _ = parse_document(dumps(doc(app, 'long_term')), load_geography().sgg_code.tolist(), [])
    assert dumps(restored) == dumps(doc(app, 'long_term'))


def test_regional_population_updates_but_manual_override_survives(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.selectbox(key='pw_region').set_value('11140').run()
    assert app.number_input(key='pw_rep_population').value == population_context('11140')['age65']
    app.number_input(key='pw_rep_population').set_value(12345.).run()
    app.selectbox(key='pw_region').set_value('11110').run()
    assert app.number_input(key='pw_rep_population').value == 12345
    app.button(key='pw_population_restore').click().run()
    assert app.number_input(key='pw_rep_population').value == 29574
