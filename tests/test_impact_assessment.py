"""Independent arithmetic and evidence-boundary checks for integrated assessment."""
from copy import deepcopy
import math

import pytest

from examples.impact_demo import demo_inputs, demo_evidence
from clicomap.planning.documents import dumps, fingerprint, make_document, parse_document, is_stale
from clicomap.planning.impact import model_request, evaluate_impact
from clicomap.planning.impact_contract import empty_assessment, validate_assessment, parse_assessment
from clicomap.planning.service import evaluate_plan
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html
from clicomap.reporting.impact import impact_csv


@pytest.fixture
def case():
    draft, inputs = demo_inputs()
    base = evaluate_plan(draft, inputs)
    draft['assessment'] = demo_evidence(base)
    return draft, inputs


def test_emission_exposure_health_welfare_manual_arithmetic(case):
    draft, inputs = case
    result = evaluate_plan(draft, inputs)
    out = result['impact']
    assert [s['status'] for s in out['stages']] == ['calculated'] * 4
    request = model_request(result)
    row = next(r for r in request['emissions'] if r['plan'] == 'A' and r['period'] == '2024' and r['region'] == '11110')
    assert row['reference'] == pytest.approx(100)
    assert row['alternative'] == pytest.approx(80)
    exposure = next(r for r in out['exposure_totals'] if r['case'] == 'central' and r['plan'] == 'A' and r['period'] == '2024' and r['group'] == '__all__')
    assert exposure['population'] == 8000
    assert exposure['person_ug_m3'] == -5000
    assert exposure['population_weighted_delta_pm25'] == -.625
    # Two age bands, each with 10 and 30 reference deaths in the two regions.
    avoided = 20 * (1 - math.exp(-.01)) + 60 * (1 - math.exp(-.005))
    health = next(r for r in out['health_totals'] if r['case'] == 'central' and r['plan'] == 'A' and r['period'] == '2024')
    assert health['avoided_cases'] == pytest.approx(avoided)
    welfare = next(r for r in out['welfare'] if r['case'] == 'central' and r['plan'] == 'A')
    factor = 1 / 1.05 + 1 / 1.05**2
    assert welfare['net_benefit_pv_million_krw'] == pytest.approx(avoided * 100 * factor - 10 - factor)
    assert welfare['benefit_cost_ratio'] == pytest.approx((avoided * 100 * factor + factor) / (10 + 2 * factor))
    assert out['ranking'] == 'B_higher_in_all_cases'
    assert out['policy_effect_validated'] is False


def test_snapshot_roundtrip_is_frozen_and_reports_escape(case):
    draft, inputs = case
    draft['assessment']['health']['source'] = '<script>alert(1)</script>'
    result = evaluate_plan(draft, inputs)
    doc = make_document(draft, result)
    assert parse_document(dumps(doc), inputs.codes, [])[0] == doc
    for report in (report_html(result, {}), detailed_report_html(result, {})):
        assert '<script>alert' not in report and '&lt;script&gt;' in report
        assert '인구가중' in report and '순편익' in report and '신뢰구간' in report
    assert b'net_benefit_pv_million_krw' in impact_csv(result)
    draft['assessment']['health']['beta_per_ug_m3']['central'] = .02
    assert is_stale(result, draft, inputs.versions)
    assert result['input']['assessment']['health']['beta_per_ug_m3']['central'] == .01


@pytest.mark.parametrize('mutation', ['policy', 'year', 'inventory', 'emission', 'response_hash'])
def test_concentration_binding_rejects_wrong_input(case, mutation):
    draft, inputs = case
    if mutation == 'policy':
        draft['plans']['A'][0]['reduction_pct'] = 21.
    elif mutation == 'year':
        draft['end_year'] = 2026
    elif mutation == 'inventory':
        inputs.versions['inventory'] = 'different'
    elif mutation == 'emission':
        inputs.capss.loc[0, 'nox_tpy'] = 110
    else:
        draft['assessment']['response']['request_hash'] = '0' * 64
    with pytest.raises(ValueError, match='현재 정책'):
        evaluate_plan(draft, inputs)


def test_missing_stages_remain_missing_and_costs_do_not_change_model_binding(case):
    draft, inputs = case
    original_hash = draft['assessment']['response']['request_hash']
    draft['decision_support']['economics']['plans']['A']['investment'] = 12
    assert model_request(evaluate_plan(draft, inputs))['request_hash'] == original_hash
    draft['assessment'] = empty_assessment()
    result = evaluate_plan(draft, inputs)
    assert all(s['status'] == 'missing' for s in result['impact']['stages'])
    assert not result['impact']['welfare']
    assert all(r['delta_pm25'] is None for r in result['records'])


@pytest.mark.parametrize('mutation', ['missing_population', 'duplicate_population', 'overlap', 'nan', 'missing_rate', 'wrong_cases', 'partial_age', 'duplicate_response', 'partial_response', 'unequal_reference', 'negative_concentration', 'price_year', 'double_count'])
def test_invalid_evidence_fails_closed(case, mutation):
    draft, inputs = case
    config = draft['assessment']
    pop = config['population']['rows']
    if mutation == 'missing_population':
        pop.pop()
    elif mutation == 'duplicate_population':
        pop.append(deepcopy(pop[0]))
    elif mutation == 'overlap':
        for r in pop:
            if r['group'] == '65+': r['age_min'] = 64
    elif mutation == 'nan':
        pop[0]['population'] = float('nan')
    elif mutation == 'missing_rate':
        config['health']['baseline_rates'].pop()
    elif mutation == 'wrong_cases':
        config['health']['beta_per_ug_m3'].pop('smaller')
    elif mutation == 'partial_age':
        config['health']['age_min'] = 35
    elif mutation == 'duplicate_response':
        config['response']['cases']['central'].append(deepcopy(config['response']['cases']['central'][0]))
    elif mutation == 'partial_response':
        config['response']['cases']['central'].pop()
    elif mutation == 'unequal_reference':
        config['response']['cases']['central'][0]['reference_pm25'] = 19.
    elif mutation == 'negative_concentration':
        config['response']['cases']['central'][0]['delta_pm25'] = -21
    elif mutation == 'price_year':
        config['valuation']['cost_price_year'] = 2023
    else:
        config['valuation']['savings_exclude_health'] = False
    with pytest.raises(ValueError):
        evaluate_plan(draft, inputs)


def test_adverse_effect_zero_cost_and_ranking_reversal_are_preserved(case):
    draft, inputs = case
    for row in draft['assessment']['response']['cases']['smaller']:
        if row['plan'] == 'B': row['delta_pm25'] = .3
    draft['decision_support']['economics']['plans']['A'] = dict(investment=0., operating=0., savings=0., disruption=0.)
    out = evaluate_plan(draft, inputs)['impact']
    assert any(r['avoided_cases'] < 0 for r in out['health'])
    assert all(r['benefit_cost_ratio'] is None for r in out['welfare'] if r['plan'] == 'A')
    assert out['ranking'] == 'not_robust'


@pytest.mark.parametrize('field', ['impact', 'emissions', 'missing_impact'])
def test_saved_tampering_is_rejected_even_with_rehashed_output(case, field):
    draft, inputs = case
    result = evaluate_plan(draft, inputs)
    if field == 'impact':
        result['impact']['welfare'][0]['net_benefit_pv_million_krw'] = 999999
        result['impact_hash'] = fingerprint(result['impact'])
    elif field == 'emissions':
        # Frozen ledger feeds the model hash; changing it invalidates response binding.
        result['series'][0]['reference_emission_tonnes'] += 1
    else:
        result.pop('impact')
    with pytest.raises(ValueError):
        parse_document(dumps(make_document(draft, result)), inputs.codes, [])


def test_zero_population_has_no_division_and_incomplete_costs_no_welfare(case):
    draft, inputs = case
    for row in draft['assessment']['population']['rows']:
        row['population'] = 0
    draft['decision_support']['economics']['plans']['B']['operating'] = None
    out = evaluate_plan(draft, inputs)['impact']
    assert all(r['population_weighted_delta_pm25'] is None for r in out['exposure_totals'])
    assert all(r['avoided_cases'] == 0 for r in out['health'])
    assert not out['welfare']


def test_research_curve_exposure_does_not_become_annual_health(case, curve):
    draft, inputs = case
    from clicomap.planning.drafts import new_draft
    from dataclasses import replace
    research = new_draft('research', '44')
    research['reductions']['A'] = 10
    config = deepcopy(draft['assessment'])
    config['response'] = None
    config['population']['rows'] = [dict(period='representative_four_months', region=r, group='30+', age_min=30, age_max=130, population=1000) for r in curve.bundle['receptor_ids']]
    research['assessment'] = config
    out = evaluate_plan(research, replace(inputs, curve=curve))['impact']
    assert out['exposure'] and not out['health'] and not out['welfare']
    assert out['stages'][2]['status'] == 'unsupported'


def test_invalid_json_and_extra_fields_rejected():
    with pytest.raises(ValueError): parse_assessment(b'{')
    with pytest.raises(ValueError): validate_assessment(empty_assessment() | {'unexpected': 1})


@pytest.mark.parametrize('mutation', ['unit', 'period', 'zero_emissions', 'identical_ab'])
def test_response_units_and_equal_packages(case, mutation):
    draft, inputs = case
    response = draft['assessment']['response']
    if mutation == 'unit':
        response['concentration_unit'] = 'mg_m3'
    elif mutation == 'period':
        response['period_kind'] = 'window_mean'
    else:
        if mutation == 'zero_emissions':
            draft['plans']['A'] = []
        else:
            draft['plans']['B'] = deepcopy(draft['plans']['A'])
        plain = deepcopy(draft)
        plain.pop('assessment')
        response['request_hash'] = model_request(evaluate_plan(plain, inputs))['request_hash']
    with pytest.raises(ValueError):
        evaluate_plan(draft, inputs)


def test_short_term_response_links_but_annual_health_is_rejected(case):
    draft, inputs = case
    from clicomap.planning.drafts import new_draft
    short = new_draft('emissions', inputs.codes[0], project_kind='short_term')
    short.update(year=2024, end_year=2024, start='2024-01-01', end='2024-01-03')
    # No policy change -> the only valid concentration response is zero.
    base = evaluate_plan(short, inputs)
    config = deepcopy(draft['assessment'])
    request = model_request(base)
    config['response'].update(request_hash=request['request_hash'], period_kind='window_mean',
        cases={'central': [dict(plan='A', period=request['periods'][0], region=r, reference_pm25=20., delta_pm25=0.) for r in inputs.codes]})
    config['population']['rows'] = [dict(period=request['periods'][0], region=r, group='30+', age_min=30, age_max=130, population=1000.) for r in inputs.codes]
    short['assessment'] = config
    out = evaluate_plan(short, inputs)['impact']
    assert out['concentration'] and out['exposure']
    assert out['stages'][2]['status'] == 'unsupported' and not out['welfare']
