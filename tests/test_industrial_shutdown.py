"""Sourced cohort mass, safe scope, saved evidence, and the officer A/B journey."""
from copy import deepcopy
from io import StringIO
import json
import pandas as pd
import pytest

from planning_support import doc, data
from clicomap.planning.industrial_shutdown import make_shutdown, result_cards
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.drafts import new_draft
from clicomap.planning.documents import make_document, dumps, parse_document
from clicomap.planning.service import evaluate_plan
from clicomap.planning.economics import empty_economics
from clicomap.planning.daily_export import export_daily_csv
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html
from clicomap.reporting.project_export import regional_results_csv, project_series_csv
from clicomap.scenarios.regional import PolicyScenario
from clicomap.scenarios.assessment import simulate_paired, ReferencePathway, _PreparedAssessment
from clicomap.scenarios.industrial_shutdown import BASIS, CONDITION


def setup_case():
    draft = new_draft('emissions', '11110', 2023, 'short_term')
    draft.update(start='2024-01-01', end='2024-01-10', year=2024, example=False)
    spec = make_shutdown('11110', draft['start'], draft['end'], 'NOx', 36.6, 2023, '2023 TMS / 보일러 1호기 / NOx')
    draft['plans']['A'] = [spec]
    capss = pd.DataFrame([{'sgg_code': code, 'year': 2023, 'sector': sector, 'nox_tpy': value, 'sox_tpy': value / 10}
        for code in ['11110', '11140'] for sector, value in [('에너지산업 연소', 100.), ('제조업 연소', 50.), ('생산공정', 500.), ('도로이동오염원', 100.)]])
    edges = pd.DataFrame([('11110', '11140', 10., 90., False), ('11140', '11110', 10., 270., False)],
        columns=['source_sgg', 'receptor_sgg', 'distance_km', 'bearing_deg', 'adjacent'])
    inputs = PlanningInputs(('11110', '11140'), {'response_model': 'test', 'policy_templates': BASIS}, capss, edges)
    return draft, inputs


def test_mass_uses_target_emissions_not_whole_industry_and_matches_scalar_growth():
    draft, inputs = setup_case()
    draft['activity'] = 10.
    calc = evaluate_plan(draft, inputs)
    row = next(r for r in calc['records'] if r['region'] == '11110')
    assert row['reduction_tonnes'] == pytest.approx(1.1)  # 36.6 * 1.1 * 10 / 366
    assert row['delta_pm25'] is None and not row['policy_effect_validated']
    assert CONDITION in calc['conditions']
    policy = PolicyScenario(**draft['plans']['A'][0])
    args = (inputs.capss, inputs.edges, inputs.codes, [policy], '2024-01-05', 2023)
    scalar = simulate_paired(*args, pathway=ReferencePathway(10.))
    prepared = _PreparedAssessment(inputs.capss, inputs.edges, inputs.codes, 2023, 'NOx', 180., 70.)
    fast = simulate_paired(*args, pathway=ReferencePathway(10.), prepared=prepared)
    assert scalar.delta_emission_tpy.tolist() == pytest.approx(fast.delta_emission_tpy.tolist())
    assert scalar.delta_emission_tpy.iloc[0] == pytest.approx(-40.26)


@pytest.mark.parametrize('change', [dict(shutdown_baseline_tpy=0), dict(shutdown_baseline_tpy=float('nan')),
    dict(shutdown_baseline_tpy=True), dict(shutdown_source=' '), dict(shutdown_baseline_year=2024),
    dict(efficiency=.9), dict(reduction_pct=50), dict(active_dates=['2024-01-01']),
    dict(effect_mode='persistent'), dict(pollutants=['PM2.5']), dict(targets=['11110', '11140']),
    dict(input_basis='detailed')])
def test_invalid_scopes_and_hidden_assumptions_rejected(change):
    draft, inputs = setup_case()
    draft['plans']['A'][0].update(change)
    with pytest.raises(ValueError):
        evaluate_plan(draft, inputs)


def test_unmatched_year_oversized_cohort_missing_inventory_and_overlap_are_blocked():
    draft, inputs = setup_case()
    for change in [dict(shutdown_baseline_year=2022), dict(shutdown_baseline_tpy=160.)]:
        edited = deepcopy(draft)
        edited['plans']['A'][0].update(change)
        with pytest.raises(ValueError):
            evaluate_plan(edited, inputs)
    edited = deepcopy(draft)
    edited['plans']['A'].append({**edited['plans']['A'][0], 'shutdown_source': '다른 자료라고 적어도 대상 중복 가능'})
    with pytest.raises(ValueError, match='겹칩니다'):
        evaluate_plan(edited, inputs)
    missing = inputs.capss.copy()
    missing.loc[missing.sector.eq('제조업 연소'), 'nox_tpy'] = float('nan')
    with pytest.raises(ValueError, match='부족'):
        evaluate_plan(draft, PlanningInputs(inputs.codes, inputs.versions, missing, inputs.edges))


def test_full_cohort_has_no_negative_emissions_and_low_level_overlap_is_rejected():
    draft, inputs = setup_case()
    draft['plans']['A'][0]['shutdown_baseline_tpy'] = 150.
    draft['activity'] = -30.
    calc = evaluate_plan(draft, inputs)
    row = next(r for r in calc['records'] if r['region'] == '11110')
    assert row['reduction_tonnes'] == pytest.approx(150 * .7 * 10 / 366)
    assert row['scenario_emission_tonnes'] >= 0
    policy = PolicyScenario(**draft['plans']['A'][0])
    with pytest.raises(ValueError, match='겹칩니다'):
        simulate_paired(inputs.capss, inputs.edges, inputs.codes, [policy, policy], '2024-01-01', 2023)


def test_year_boundary_schedule_reference_and_card_missing_vs_zero_cost():
    draft, inputs = setup_case()
    draft.update(start='2024-12-28', end='2025-01-03')
    spec = draft['plans']['A'][0]
    spec.update(start_date='2024-12-28', end_date='2025-01-03')
    draft['reference_mode'] = 'planned'
    draft['plans']['reference'] = [{**spec, 'shutdown_baseline_tpy': 18.3}]
    draft['b_enabled'] = True
    draft['plans']['B'] = [{**spec, 'end_date': '2024-12-29'}]
    calc = evaluate_plan(draft, inputs)
    cards = result_cards(calc)
    assert cards[0]['reduction_tonnes'] == pytest.approx(18.3 * (4/366 + 3/365))
    assert cards[1]['reduction_tonnes'] < 0  # weaker than planned reference
    assert cards[0]['net_cost'] is None
    costs = empty_economics()
    costs.update(enabled=True)
    costs['plans']['A'] = dict(investment=0., operating=0., savings=0., disruption=0.)
    draft['decision_support'] = {'version': 1, 'economics': costs}
    assert result_cards(evaluate_plan(draft, inputs))[0]['net_cost'] == 0
    assert result_cards(evaluate_plan(draft, inputs))[1]['net_cost'] is None


def test_saved_result_reports_and_all_exports_keep_evidence(tmp_path):
    draft, inputs = setup_case()
    draft['plans']['A'][0]['shutdown_source'] = '<script>bad()</script> 2023 source'
    calc = evaluate_plan(draft, inputs)
    document = make_document(draft, calc)
    restored, _ = parse_document(dumps(document), inputs.codes, [])
    assert dumps(restored) == dumps(document)
    for html in (report_html(calc, {}), detailed_report_html(calc, {})):
        assert '전면중단 포함 계획' in html and '순비용' in html
        assert '<script>bad()' not in html and '&lt;script&gt;bad()' in html
        assert '조건부 산정' in html and '잔류·재가동' in html
    exported = [pd.read_csv(StringIO(content.decode('utf-8-sig'))) for content in
                (regional_results_csv(calc, {}), project_series_csv(calc))]
    path = tmp_path / 'shutdown.csv'
    export_daily_csv(calc, inputs, path, {})
    exported.append(pd.read_csv(path, dtype={'region': str}))
    for frame in exported:
        assert set(frame.comparison_basis) == {'전면중단 자료 산정 포함'}
        assert json.loads(frame.shutdown_sources.iloc[0])[0]['tonnes_per_year'] == 36.6
    assert exported[-1].loc[exported[-1].region.eq('11110'), 'reduction_tonnes'].sum() == pytest.approx(1.)


def test_ui_add_copy_edit_cancel_switch_calculate_and_save(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.radio(key='short_term_rp_input_mode').set_value(BASIS).run()
    assert app.button(key='short_term_rp_submit').disabled
    app.number_input(key='short_term_rp_shutdown_amount').set_value(20.).run()
    assert app.button(key='pw_calculate').disabled
    app.text_input(key='short_term_rp_shutdown_source').set_value('2023 TMS / 보일러 / NOx').run()
    app.button(key='short_term_rp_submit').click().run()
    assert not app.exception and not app.error
    assert app.number_input(key='short_term_rp_shutdown_amount').value == 0
    app.button(key='pw_copy_b').click().run()
    app.button(key='edit_regional_policies_b_0').click().run()
    app.number_input(key='short_term_rp_shutdown_amount').set_value(40.).run()
    app.button(key='short_term_rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    document = doc(app, 'short_term')
    cards = result_cards(document['calculation'])
    assert cards[1]['reduction_tonnes'] == pytest.approx(cards[0]['reduction_tonnes'] * 2)
    assert document['draft']['plans']['A'][0]['shutdown_baseline_tpy'] == 20.
    assert not next(w for w in app.get('download_button') if w.key == 'pw_save').proto.disabled
    app.button(key='edit_regional_policies_b_0').click().run()
    app.number_input(key='short_term_rp_shutdown_amount').set_value(80.).run()
    app.button(key='short_term_rp_cancel').click().run()
    assert not app.button(key='pw_calculate').disabled
    assert doc(app, 'short_term')['draft']['plans']['B'][0]['shutdown_baseline_tpy'] == 40.
    app.radio(key='pw_mode').set_value('long_term').run()
    assert app.radio(key='long_term_rp_input_mode').value != BASIS
    app.radio(key='pw_mode').set_value('short_term').run()
    assert not app.exception
    restored, _ = parse_document(dumps(doc(app, 'short_term')), data.load_geography().sgg_code.tolist(), [])
    assert restored['calculation']['input_hash'] == document['calculation']['input_hash']


def test_ui_context_change_cannot_reinterpret_unsaved_source_as_another_pollutant(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.radio(key='short_term_rp_input_mode').set_value(BASIS).run()
    app.number_input(key='short_term_rp_shutdown_amount').set_value(20.)
    app.text_input(key='short_term_rp_shutdown_source').set_value('NOx only source').run()
    app.selectbox(key='pw_pollutant').set_value('SOx').run()
    assert not app.exception
    assert app.number_input(key='short_term_rp_shutdown_amount').value == 0
    assert app.text_input(key='short_term_rp_shutdown_source').value == ''
    assert app.button(key='short_term_rp_submit').disabled
