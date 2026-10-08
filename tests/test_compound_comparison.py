"""Independent mass/calendar, cost union, sensitivity and saved-evidence checks."""
from copy import deepcopy
from dataclasses import asdict
import io

import pandas as pd
import pytest

from clicomap.planning.compound_comparison import defaults, analyze_compound_comparison, validate_saved_analysis
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.documents import make_document, dumps, fingerprint, parse_document
from clicomap.planning.drafts import new_draft
from clicomap.planning.economics import compare_costs
from clicomap.planning.impact import model_request
from clicomap.planning.service import evaluate_plan
from clicomap.scenarios.regional import PolicyScenario
from clicomap.reporting.compound_comparison import export_csv
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html


def compound_fixture(start='2026-10-08', end='2026-10-14'):
    region, other = '11110', '11140'
    d = new_draft('emissions', region, project_kind='short_term')
    d.update(year=int(start[:4]), end_year=int(end[:4]), start=start, end=end,
             b_enabled=True, activity=0., factor=0.)
    for plan, vehicle, industry, compliance in [('A', 50., 20., .8), ('B', 40., 30., .7)]:
        d['plans'][plan] = [asdict(PolicyScenario('vehicle_restriction', (region,), start, end, vehicle,
            effect_mode='temporary', compliance_fraction=compliance, activity_reduction_fraction=.5,
            pollutants=('NOx',), target_group='합성 대상 차량군', assumption_note='합성 차량 검증 가정')),
            asdict(PolicyScenario('industrial_control', (region,), start, end, industry,
            effect_mode='temporary', efficiency=.7,
            pollutants=('NOx',), assumption_note='합성 사업장 검증 가정'))]
    d['compound_comparison'] = defaults(d)
    sectors = ['도로이동오염원', '에너지산업 연소', '제조업 연소', '생산공정']
    capss = pd.DataFrame([dict(sgg_code=code, year=2023, sector=s, nox_tpy=v)
        for code in (region, other) for s, v in zip(sectors, [365., 730., 365., 365.])])
    edges = pd.DataFrame([dict(source_sgg=a, receptor_sgg=b, distance_km=10., bearing_deg=90., adjacent=False)
                         for a, b in [(region, other), (other, region)]])
    return d, PlanningInputs((region, other), {'response_model': 'synthetic_compound', 'capss': 'synthetic'}, capss, edges)


def priced(d, fixed=1., daily=2.):
    for entries in d['compound_comparison']['costs'].values():
        for entry in entries.values():
            entry.update(fixed=fixed, daily=daily, source='합성 검증 비용 가정')
    return d


@pytest.mark.parametrize('start,end', [('2026-10-08', '2026-10-14'), ('2023-12-29', '2024-01-04'), ('2024-02-27', '2024-03-03')])
def test_engine_parity_nonmutation_and_annual_shares(start, end):
    d, inputs = compound_fixture(start, end)
    if start.startswith('2023'):
        d['base_year'] = 2022
        inputs.capss['year'] = 2022
    before = dumps(d)
    baseline = inputs.capss.copy(deep=True)
    calculation = evaluate_plan(d, inputs)
    a = calculation['compound_analysis']
    for plan in ('A', 'B'):
        expected = sum(r['reduction_tonnes'] for r in a['policy_evidence'] if r['plan'] == plan)
        actual = next(r['reduction_tonnes'] for r in calculation['records'] if r['region'] == d['region'] and r['plan'] == plan)
        assert actual == pytest.approx(expected, abs=1e-10)
    if start == '2023-12-29':
        assert {r['annual_fraction'] for r in a['policy_evidence'][0]['daily']} == {1/365, 1/366}
    pd.testing.assert_frame_equal(inputs.capss, baseline)
    assert dumps(d) == before


def test_union_cost_and_same_cost_for_cards_budget_and_base_case():
    d, inputs = compound_fixture()
    priced(d)
    d['plans']['A'][0]['active_dates'] = ['2026-10-08', '2026-10-09']
    d['plans']['A'][1]['active_dates'] = ['2026-10-09', '2026-10-10']
    from clicomap.planning.decision_review import defaults as review_defaults
    d['decision_review'] = review_defaults()
    d['decision_review'].update(budget_million_krw=17., constraint_source='합성 예산 상한')
    calculation = evaluate_plan(d, inputs)
    rows = calculation['compound_analysis']['cost_evidence']
    shared = next(r for r in rows if r['plan'] == 'A' and r['key'] == 'shared')
    assert shared['days'] == 3
    assert shared['total'] == 7.
    total = next(r for r in compare_costs(d, calculation) if r['plan'] == 'A')['total_cost']
    assert total == 17.
    base = next(r for r in calculation['compound_analysis']['cases'] if r['case'] == 'base')
    assert base['plans']['A']['cost_million_krw'] == total
    review = calculation['decision_review_result']['plans'][0]
    assert review['budget_outlay_million_krw'] == total
    assert review['checks'][0]['status'] == 'pass'
    from clicomap.dashboard.result_cards import card_values
    assert card_values(calculation, 'A')['cost'] == total


def test_missing_costs_are_unknown_and_explicit_zero_is_free():
    d, inputs = compound_fixture()
    a = analyze_compound_comparison(d, inputs.capss)
    assert all(r['plans']['A']['cost_million_krw'] is None for r in a['cases'])
    assert all(r['preferred_cost_effectiveness'] == 'incomplete' for r in a['cases'])
    priced(d, 0., 0.)
    a = analyze_compound_comparison(d, inputs.capss)
    assert all(r['plans']['A']['cost_million_krw'] == 0. for r in a['cases'])
    assert all(r['preferred_cost_effectiveness'] == 'tie' for r in a['cases'])


@pytest.mark.parametrize('change', ['missing', 'nan', 'negative', 'duplicate'])
def test_missing_inventory_is_rejected_even_with_zero_intervention(change):
    d, inputs = compound_fixture()
    for plan in ('A', 'B'):
        for record in d['plans'][plan]:
            record['reduction_pct'] = 0.
    capss = inputs.capss.copy()
    if change == 'missing':
        capss = capss.drop(index=1)
    elif change == 'duplicate':
        capss = pd.concat([capss, capss.iloc[[1]]])
    else:
        capss.loc[1, 'nox_tpy'] = float('nan') if change == 'nan' else -1.
    with pytest.raises(ValueError, match='완전한 NOx 재고'):
        analyze_compound_comparison(d, capss)


def test_common_factors_saturation_and_true_ranking_crossing():
    d, inputs = compound_fixture()
    for plan in ('A', 'B'):
        for record in d['plans'][plan]:
            record.update(reduction_pct=0., compliance_fraction=1., efficiency=1., activity_reduction_fraction=1.)
    d['plans']['A'][0]['reduction_pct'] = 100.
    d['plans']['B'][0].update(reduction_pct=80., compliance_fraction=.8)
    d['plans']['B'][1].update(reduction_pct=8.)
    a = analyze_compound_comparison(d, inputs.capss)
    threshold = next(r for r in a['break_even'] if r['variable'] == 'compliance' and r['metric'] == 'reduction_tonnes')
    assert threshold['status'] == 'crossing'
    assert threshold['values'] == pytest.approx([1460 * .08 / (365 * (1 - .8 * .8)),
                                               (365 - 1460 * .08) / (365 * .8 * .8)])
    assert threshold['ranking_reverses']
    high = next(r for r in a['cases'] if r['case'] == 'high')
    assert high['assumptions'] == {v: d['compound_comparison']['ranges'][v][2] for v in high['assumptions']}
    assert next(r for r in high['applied'] if r['plan'] == 'A' and r['key'] == 'vehicle')['compliance_capped']
    activity = next(r for r in a['break_even'] if r['variable'] == 'activity' and r['metric'] == 'reduction_tonnes')
    assert activity['status'] == 'no_crossing'


def test_scope_and_zero_source_validation():
    d, inputs = compound_fixture()
    d['compound_comparison']['costs']['A']['vehicle']['fixed'] = 0.
    with pytest.raises(ValueError, match='근거'):
        evaluate_plan(d, inputs)
    priced(d)
    d['plans']['A'][1]['effect_mode'] = 'persistent'
    with pytest.raises(ValueError, match='해당 유형'):
        evaluate_plan(d, inputs)


def test_road_search_cannot_overwrite_compound_packages():
    from clicomap.planning.candidate_explorer import defaults as search_defaults, explore, apply_pair
    d, inputs = compound_fixture()
    before = dumps(d)
    road = deepcopy(d)
    road.pop('compound_comparison')
    config = search_defaults(road)
    config['costs'] = dict(setup=0., per_day=0., per_compliance_day=0.)
    config['source'] = '합성 탐색 비용'
    result = explore(road, inputs.capss, config)
    candidate = result['candidates'][0]['candidate_id']
    with pytest.raises(ValueError, match='복합 비교'):
        explore(d, inputs.capss, config)
    with pytest.raises(ValueError, match='복합 A/B'):
        apply_pair(d, result, candidate, candidate, inputs.capss)
    assert dumps(d) == before


def test_saved_analysis_replay_tamper_and_physical_request_hash():
    d, inputs = compound_fixture()
    priced(d)
    calculation = evaluate_plan(d, inputs)
    document = make_document(d)
    document['calculation'] = calculation
    restored, _ = parse_document(dumps(document), inputs.codes, [])
    assert dumps(restored['calculation']) == dumps(calculation)
    tampered = deepcopy(calculation)
    tampered['compound_analysis']['cases'][0]['plans']['A']['reduction_tonnes'] += 1.
    tampered['compound_analysis_hash'] = fingerprint(tampered['compound_analysis'])
    with pytest.raises(ValueError, match='입력 식'):
        validate_saved_analysis(tampered)
    changed = deepcopy(calculation)
    changed['input']['compound_comparison']['source'] = '다른 가격 가정'
    assert model_request(changed)['request_hash'] == model_request(calculation)['request_hash']
    orphan = deepcopy(calculation)
    orphan['input'].pop('compound_comparison')
    with pytest.raises(ValueError, match='대응하는 입력'):
        validate_saved_analysis(orphan)


def test_snapshot_exports_escape_text_and_include_hash_and_provenance():
    d, inputs = compound_fixture()
    priced(d)
    d['compound_comparison']['costs']['A']['vehicle']['source'] = '<script>unsafe</script>'
    calculation = evaluate_plan(d, inputs)
    for renderer in (report_html, detailed_report_html):
        html = renderer(calculation, {})
        assert '차량＋사업장 복합 NOx 비교' in html
        assert '<script>unsafe</script>' not in html
        assert '&lt;script&gt;unsafe&lt;/script&gt;' in html
    for kind in ('evidence', 'costs', 'sensitivity'):
        table = pd.read_csv(io.BytesIO(export_csv(calculation, kind)))
        assert set(table['분석 해시']) == {calculation['compound_analysis_hash']}
        assert set(table['CAPSS 기준연도']) == {2023}
