"""Decision explanations must withstand missing evidence and match the mass engine."""
from copy import deepcopy
from dataclasses import asdict

import pandas as pd
import pytest

from clicomap.planning.candidate_decision import case_defaults
from clicomap.planning.candidate_explorer import defaults, explore, apply_pair
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.documents import dumps, make_document, parse_document, fingerprint
from clicomap.planning.drafts import new_draft
from clicomap.planning.service import evaluate_plan
from clicomap.reporting.candidate_decision import decision_brief, pair_cases
from clicomap.scenarios.regional import PolicyScenario


@pytest.fixture
def decision_case():
    draft = new_draft('emissions', '11110', project_kind='short_term')
    draft.update(start='2025-01-01', end='2025-01-07', year=2025)
    capss = pd.DataFrame(dict(sgg_code=['11110', '11140'], sector=['도로이동오염원'] * 2,
        year=[2023] * 2, nox_tpy=[3650., 100.]))
    edges = pd.DataFrame(dict(source_sgg=['11110', '11140'], receptor_sgg=['11140', '11110'],
        distance_km=[10., 10.], bearing_deg=[90., 270.], adjacent=[False, False]))
    inputs = PlanningInputs(('11110', '11140'), {'response_model': 'synthetic-decision-test'}, capss, edges)
    config = defaults(draft)
    config.update(source='合成資料 / 명시적 가정', budget_million_krw=8., minimum_reduction_tonnes=4.,
        max_restriction_days=3, compliance_grid=[.5, 1.], costs=dict(setup=2., per_day=1., per_compliance_day=2.))
    return draft, inputs, config


def test_single_and_joint_relaxation_really_produce_feasible_candidates(decision_case):
    draft, inputs, config = decision_case
    config.update(budget_million_krw=4., minimum_reduction_tonnes=5., max_restriction_days=1)
    result = explore(draft, inputs.capss, config)
    assert result['feasible_count'] == 0
    guide = result['decision']['relaxations']
    assert guide['single']['budget_million_krw']['value'] == 5.
    assert guide['single']['minimum_reduction_tonnes']['value'] == 2.5
    assert 'max_restriction_days' not in guide['single']  # More days alone cannot satisfy this budget.
    for proposed in guide['joint']:
        changed = {**deepcopy(config), **proposed['conditions']}
        fresh = explore(draft, inputs.capss, changed)
        assert next(r for r in fresh['candidates'] if r['candidate_id'] == proposed['candidate_id'])['status'] == 'pass'
    assert not guide['changes_applied']
    assert result['input'] == config


def test_zero_limit_has_day_guidance_and_unknown_costs_are_not_relaxed_away(decision_case):
    draft, inputs, config = decision_case
    config['max_restriction_days'] = 0
    result = explore(draft, inputs.capss, config)
    assert result['candidates'] == []
    assert result['decision']['relaxations']['single']['max_restriction_days']['value'] == 1
    config.update(max_restriction_days=3)
    config['costs']['setup'] = None
    result = explore(draft, inputs.capss, config)
    assert result['decision']['missing_cost_fields'] == ['setup']
    assert result['decision']['unknown_budget_count'] > 0
    assert result['decision']['relaxations']['joint'] == []
    assert result['decision']['relaxations']['single'] == {}
    config['budget_million_krw'] = None
    result = explore(draft, inputs.capss, config)
    assert result['feasible_count'] > 0
    assert all(r['budget_remaining'] is None for r in result['decision']['margins'])


@pytest.mark.parametrize('start,end', [('2025-01-01', '2025-01-07'), ('2024-12-29', '2025-01-04')])
def test_same_cases_fixed_schedule_and_perturbed_reference_match_actual_engine(decision_case, start, end):
    draft, inputs, config = decision_case
    from clicomap.planning.road_comparison import defaults as road_defaults
    draft.update(start=start, end=end, year=int(start[:4]), activity=2., factor=-1.)
    fresh = defaults(draft)
    config.update(template=fresh['template'], eligible_dates=fresh['eligible_dates'])
    draft['road_comparison'] = road_defaults(draft)
    draft['road_comparison']['profile'].update(mode='calendar', weekday=1., weekend=.6,
        holiday=.4, holidays=['2025-01-01'], months=[.8] + [1.] * 10 + [1.2], source='합성 계절·공휴일 가정')
    ref_day = (pd.Timestamp(start) + pd.Timedelta(days=2)).date().isoformat()
    draft['reference_mode'] = 'planned'
    draft['plans']['reference'] = [asdict(PolicyScenario('vehicle_restriction', ('11110',), draft['start'], draft['end'],
        20., effect_mode='temporary', pollutants=('NOx',), active_dates=(ref_day,), compliance_fraction=.8,
        activity_reduction_fraction=.9, target_group='합성 예정 기준'))]
    config['decision_cases'] = case_defaults()
    config['decision_cases']['source'] = '합성 비교: 동일한 배율, 관측 확률 아님'
    config['decision_cases']['cases'][0].update(compliance=.5, activity=.7, driving_reduction=.6, cost=1.5)
    config['decision_cases']['cases'][2].update(compliance=2., activity=1.2, driving_reduction=2., cost=.8)
    result = explore(draft, inputs.capss, config, inputs.versions)
    group = result['decision']['cases']
    for candidate_id in (result['cheapest_id'], result['maximum_reduction_id']):
        changed = apply_pair(draft, result, candidate_id, candidate_id, inputs.capss, inputs.versions)
        original_dates = changed['plans']['A'][0]['active_dates']
        for case in config['decision_cases']['cases']:
            trial = deepcopy(changed)
            for plan in ('A', 'B', 'reference'):
                for policy in trial['plans'][plan]:
                    policy['compliance_fraction'] = min(1., policy['compliance_fraction'] * case['compliance'])
                    policy['activity_reduction_fraction'] = min(1., policy['activity_reduction_fraction'] * case['driving_reduction'])
            for plan in ('A', 'B'):
                trial['road_comparison']['compliance'][plan] = [0., trial['plans'][plan][0]['compliance_fraction'], 1.]
            trial['candidate_explorer'] = deepcopy(config)
            scaled = inputs.capss.copy()
            scaled['nox_tpy'] *= case['activity']
            calc = evaluate_plan(trial, PlanningInputs(inputs.codes, inputs.versions, scaled, inputs.edges))
            actual = next(r for r in group['rows'] if r['candidate_id'] == candidate_id and r['case'] == case['case'])
            assert actual['reduction_tonnes'] == pytest.approx(calc['records'][0]['reduction_tonnes'], abs=1e-12)
            assert trial['plans']['A'][0]['active_dates'] == original_dates
            cost = (2 + len(original_dates) * (1 + 2 * trial['plans']['A'][0]['compliance_fraction'])) * case['cost']
            assert actual['budget_outlay'] == pytest.approx(cost)
    assert all(0 <= r['realized_compliance'] <= 1 and 0 <= r['realized_driving_reduction'] <= 1 for r in group['rows'])


def test_case_ranking_reversal_roundtrip_and_tamper_rejection(decision_case):
    draft, inputs, config = decision_case
    config['decision_cases'] = case_defaults()
    config['decision_cases']['source'] = '<script>unsafe()</script> 임의 가정'
    config['decision_cases']['cases'][2]['compliance'] = 2.
    result = explore(draft, inputs.capss, config)
    rows = pair_cases(result, 'd03-c500000', 'd02-c1000000')
    assert [r['reduction_preferred'] for r in rows] == ['B', 'B', 'A']
    brief = decision_brief(result, 'd03-c500000', 'd02-c1000000')
    assert '<script>unsafe()' not in brief and '&lt;script&gt;' in brief
    assert '성공' not in result['decision']['cases']['interpretation']
    changed = apply_pair(draft, result, result['cheapest_id'], result['maximum_reduction_id'], inputs.capss)
    restored, _ = parse_document(dumps(make_document(changed)), list(inputs.codes), [])
    assert restored['draft']['candidate_explorer']['decision_cases'] == config['decision_cases']
    forged = deepcopy(result)
    forged['decision']['cases']['robust_ids'] = ['forged']
    forged['result_hash'] = fingerprint({k: v for k, v in forged.items() if k != 'result_hash'})
    with pytest.raises(ValueError, match='원 계산'):
        apply_pair(draft, forged, result['cheapest_id'], result['maximum_reduction_id'], inputs.capss)


@pytest.mark.parametrize('field,value', [('compliance', True), ('activity', float('nan')), ('driving_reduction', -1.), ('cost', 4.)])
def test_case_contract_rejects_invalid_numbers(decision_case, field, value):
    draft, inputs, config = decision_case
    config['decision_cases'] = case_defaults()
    config['decision_cases']['source'] = '근거'
    config['decision_cases']['cases'][0][field] = value
    with pytest.raises(ValueError):
        explore(draft, inputs.capss, config)


def test_negative_net_benefit_cannot_be_fixed_by_negative_target(decision_case):
    draft, inputs, config = decision_case
    draft['reference_mode'] = 'planned'
    draft['plans']['reference'] = [asdict(PolicyScenario('vehicle_restriction', ('11110',), draft['start'], draft['end'],
        100., effect_mode='temporary', pollutants=('NOx',), target_group='합성 강한 기준'))]
    result = explore(draft, inputs.capss, config)
    assert all(r['reduction_tonnes'] < 0 for r in result['candidates'])
    assert result['decision']['relaxations']['joint'] == []
    assert 'minimum_reduction_tonnes' not in result['decision']['relaxations']['single']


def test_collection_templates_are_blank_and_keep_source_unit_missingness_contract():
    from io import BytesIO, StringIO
    import csv
    import zipfile
    from clicomap.planning.road_collection import collection_bundle, SCHEMAS
    with zipfile.ZipFile(BytesIO(collection_bundle())) as bundle:
        assert set(bundle.namelist()) == {'README.md', *SCHEMAS}
        for filename, columns in SCHEMAS.items():
            rows = list(csv.reader(StringIO(bundle.read(filename).decode('utf-8-sig'))))
            assert rows == [columns]
            assert {'source_url', 'published_at', 'retrieved_at', 'raw_sha256', 'missing_reason'} <= set(columns)
        assert '자동으로 가져오거나' in bundle.read('README.md').decode('utf-8')


def test_relaxation_never_proposes_settings_outside_valid_cost_bound(decision_case):
    draft, inputs, config = decision_case
    config.update(max_restriction_days=1, budget_million_krw=None, minimum_reduction_tonnes=20.,
        costs=dict(setup=0., per_day=4e11, per_compliance_day=1e11))
    result = explore(draft, inputs.capss, config)
    guide = result['decision']['relaxations']
    assert guide['input_bound_excluded_candidates'] > 0
    assert 'max_restriction_days' not in guide['single']  # The target would need a 4-day prefix, which cannot be entered.
    for proposal in guide['joint']:
        fresh = explore(draft, inputs.capss, {**config, **proposal['conditions']})
        assert next(r for r in fresh['candidates'] if r['candidate_id'] == proposal['candidate_id'])['status'] == 'pass'
