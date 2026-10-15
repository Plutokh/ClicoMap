"""Candidate search must agree with the actual planning engine and saved review."""
from copy import deepcopy
from dataclasses import asdict

import pandas as pd
import pytest

from clicomap.planning.candidate_explorer import defaults, explore, apply_pair
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.documents import make_document, dumps, parse_document, fingerprint
from clicomap.planning.drafts import new_draft
from clicomap.planning.service import evaluate_plan
from clicomap.planning.road_comparison import defaults as road_defaults
from clicomap.planning.impact import model_request
from clicomap.scenarios.regional import PolicyScenario


@pytest.fixture
def case():
    draft = new_draft('emissions', '11110', project_kind='short_term')
    draft.update(start='2025-01-01', end='2025-01-07', year=2025)
    capss = pd.DataFrame(dict(sgg_code=['11110', '11110'], sector=['도로이동오염원', '제조업 연소'],
        year=[2023, 2023], nox_tpy=[3650., 999999.]))
    capss = pd.concat([capss, pd.DataFrame(dict(sgg_code=['11140'], sector=['도로이동오염원'], year=[2023], nox_tpy=[100.]))], ignore_index=True)
    edges = pd.DataFrame(dict(source_sgg=['11110', '11140'], receptor_sgg=['11140', '11110'],
        distance_km=[10., 10.], bearing_deg=[90., 270.], adjacent=[False, False]))
    inputs = PlanningInputs(('11110', '11140'), {'response_model': 'synthetic-finite-grid'}, capss, edges)
    config = defaults(draft)
    config.update(budget_million_krw=8., minimum_reduction_tonnes=4., max_restriction_days=3,
        compliance_grid=[.5, 1.], source='합성 테스트: 준비 2, 일 기본 1, 준수율 100% 일 추가 2 백만원')
    config['costs'] = dict(setup=2., per_day=1., per_compliance_day=2.)
    return draft, inputs, config


def test_grid_cost_constraints_and_independent_mass(case):
    draft, inputs, config = case
    before, original = deepcopy(draft), inputs.capss.copy()
    result = explore(draft, inputs.capss, config, inputs.versions)
    assert len(result['candidates']) == 6
    # 10 t/day, 50% target. Costs have a fixed component even with partial compliance.
    assert [(r['reduction_tonnes'], r['budget_outlay']) for r in result['candidates']] == pytest.approx([
        (2.5, 4.), (5., 5.), (5., 6.), (10., 8.), (7.5, 8.), (15., 11.)])
    assert result['feasible_count'] == 4
    assert result['cheapest_id'] == 'd01-c1000000'
    assert result['maximum_reduction_id'] == 'd02-c1000000'
    assert result['candidates'][-1]['checks']['budget'] == 'fail'
    assert not result['policy_effect_validated']
    assert draft == before
    pd.testing.assert_frame_equal(inputs.capss, original)


def test_apply_pair_matches_engine_review_and_round_trip(case):
    draft, inputs, config = case
    result = explore(draft, inputs.capss, config, inputs.versions)
    changed = apply_pair(draft, result, result['cheapest_id'], result['maximum_reduction_id'], inputs.capss, inputs.versions)
    calc = evaluate_plan(changed, inputs)
    assert [r['reduction_tonnes'] for r in calc['records'] if r['region'] == '11110'] == pytest.approx([5., 10.])
    assert [r['status'] for r in calc['decision_review_result']['plans']] == ['pass', 'pass']
    restored, _ = parse_document(dumps(make_document(changed, calc)), list(inputs.codes), [])
    assert restored['draft']['candidate_explorer'] == config
    assert dumps(restored['calculation']) == dumps(calc)
    altered = deepcopy(calc)
    altered['input']['candidate_explorer']['costs']['setup'] = 9.
    assert model_request(calc)['request_hash'] == model_request(altered)['request_hash']


def test_calendar_year_boundary_reference_and_fixed_template(case):
    draft, inputs, config = case
    draft.update(start='2024-12-29', end='2025-01-04', year=2024, activity=2., factor=-1., reference_mode='planned')
    draft['plans']['reference'] = [asdict(PolicyScenario('vehicle_restriction', ('11110',), draft['start'], draft['end'],
        10., effect_mode='temporary', active_dates=('2025-01-01',), target_group='합성 기준', pollutants=('NOx',)))]
    draft['road_comparison'] = road_defaults(draft)
    draft['road_comparison']['profile'].update(mode='calendar', weekend=.4, holiday=.2, holidays=['2025-01-01'], source='연도별 합계 보존 가정')
    fresh = defaults(draft)
    config.update(template=fresh['template'], eligible_dates=fresh['eligible_dates'], schedule_order='activity')
    config['template'].update(excluded_fraction=.2, daily_start_hour=6, daily_end_hour=21, time_activity_fraction=.7, activity_reduction_fraction=.6)
    config.update(budget_million_krw=100., minimum_reduction_tonnes=0.)
    result = explore(draft, inputs.capss, config, inputs.versions)
    chosen = [r for r in result['candidates'] if r['status'] == 'pass']
    pair = apply_pair(draft, result, chosen[0]['candidate_id'], chosen[-1]['candidate_id'], inputs.capss, inputs.versions)
    calc = evaluate_plan(pair, inputs)
    assert [r['reduction_tonnes'] for r in calc['records'] if r['region'] == '11110'] == pytest.approx([chosen[0]['reduction_tonnes'], chosen[-1]['reduction_tonnes']])
    assert calc['records'][0]['scheduled_days'] == chosen[0]['scheduled_days']
    assert all('2025-01-01' not in r['active_dates'] for r in result['candidates'])


def test_missing_costs_zero_days_and_infeasible_target(case):
    draft, inputs, config = case
    config['costs']['setup'] = None
    result = explore(draft, inputs.capss, config)
    assert result['feasible_count'] == 0
    assert all(r['budget_outlay'] is None for r in result['candidates'])
    assert {r['status'] for r in result['candidates']} == {'unknown', 'fail'}
    config['max_restriction_days'] = 0
    assert explore(draft, inputs.capss, config)['candidates'] == []
    config.update(max_restriction_days=3, minimum_reduction_tonnes=999.)
    assert explore(draft, inputs.capss, config)['feasible_count'] == 0


def test_stale_data_scope_and_forged_result_cannot_transfer(case):
    draft, inputs, config = case
    result = explore(draft, inputs.capss, config)
    key = result['cheapest_id']
    changed = deepcopy(draft)
    changed['activity'] = 1.
    with pytest.raises(ValueError, match='바뀌었습니다'):
        apply_pair(changed, result, key, key, inputs.capss)
    edited = inputs.capss.copy()
    edited.loc[0, 'nox_tpy'] = 0.
    with pytest.raises(ValueError, match='바뀌었습니다'):
        apply_pair(draft, result, key, key, edited)
    forged = deepcopy(result)
    forged['candidates'][1]['budget_outlay'] = 0.
    forged['result_hash'] = fingerprint({k: v for k, v in forged.items() if k != 'result_hash'})
    with pytest.raises(ValueError, match='원 계산'):
        apply_pair(draft, forged, key, key, inputs.capss)


@pytest.mark.parametrize('field,value', [('budget_million_krw', True), ('minimum_reduction_tonnes', float('nan')),
    ('max_restriction_days', 2.5), ('eligible_dates', ['2025-02-01']), ('eligible_dates', [{}]), ('compliance_grid', [.7, .7])])
def test_invalid_search_contract(case, field, value):
    draft, inputs, config = case
    config[field] = value
    with pytest.raises(ValueError):
        explore(draft, inputs.capss, config)


def test_exact_target_boundary_matches_review_and_fine_grid_ids(case):
    draft, inputs, config = case
    inputs.capss.loc[0, 'nox_tpy'] = 117.319
    config.update(minimum_reduction_tonnes=0., compliance_grid=[.33333331, .33333332])
    result = explore(draft, inputs.capss, config, inputs.versions)
    assert len({r['candidate_id'] for r in result['candidates']}) == len(result['candidates'])
    config['minimum_reduction_tonnes'] = result['candidates'][0]['reduction_tonnes']
    result = explore(draft, inputs.capss, config, inputs.versions)
    first = result['candidates'][0]
    pair = apply_pair(draft, result, first['candidate_id'], first['candidate_id'], inputs.capss, inputs.versions)
    calc = evaluate_plan(pair, inputs)
    assert calc['records'][0]['reduction_tonnes'] == first['reduction_tonnes']
    assert calc['decision_review_result']['plans'][0]['status'] == first['status'] == 'pass'


def test_replaced_assumptions_and_inactive_reference_are_preserved_safely(case):
    from clicomap.planning.decision_review import defaults as review_defaults
    from clicomap.planning.economics import empty_economics
    draft, inputs, config = case
    draft['plans']['reference'] = [asdict(PolicyScenario('vehicle_restriction', ('11140',), draft['start'], draft['end'],
        5., effect_mode='temporary', target_group='다른 지역의 비활성 기준', pollutants=('NOx',)))]
    draft['decision_review'] = review_defaults()
    draft['decision_review'].update(nonmonetary={'A': '이전 정책의 접근성 가정', 'B': ''}, nonmonetary_source='이전 근거')
    draft['decision_support'] = dict(version=1, economics=empty_economics())
    result = explore(draft, inputs.capss, config, inputs.versions)
    changed = apply_pair(draft, result, result['cheapest_id'], result['maximum_reduction_id'], inputs.capss, inputs.versions)
    assert changed['plans']['reference'] == draft['plans']['reference']
    assert '재검토 필요' in changed['decision_review']['nonmonetary']['A']
    assert changed['decision_support']['economics'] == empty_economics()
    config['costs']['per_day'] = 1e12
    with pytest.raises(ValueError, match='전체 추가 공공 지출'):
        explore(draft, inputs.capss, config)
