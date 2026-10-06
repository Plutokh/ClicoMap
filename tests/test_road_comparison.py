"""Independent mass, ranking, scope, replay and export checks for the road pilot."""
from copy import deepcopy
from dataclasses import asdict, replace
import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pandas as pd
import pytest

from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.documents import dumps, fingerprint, make_document, parse_document, is_stale
from clicomap.planning.drafts import new_draft
from clicomap.planning.road_comparison import defaults, activity_weights, SECTOR
from clicomap.planning.service import evaluate_plan
from clicomap.planning.validation import validate_draft
from clicomap.planning.daily_export import export_daily_csv
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html
from clicomap.reporting.project_export import project_series_csv, regional_results_csv
from clicomap.reporting.road_comparison import sensitivity_csv
from clicomap.reporting.daily_download import daily_download
from clicomap.scenarios.project_assessment import simulate_project
from clicomap.scenarios.regional import PolicyScenario


@pytest.fixture
def road_case():
    codes = ('11110', '11140')
    capss = pd.DataFrame(dict(sgg_code=[*codes, *codes], sector=[SECTOR, SECTOR, '제조업 연소', '제조업 연소'],
        year=[2023] * 4, nox_tpy=[3650., 7300., 999999., 888888.]))
    edges = pd.DataFrame(dict(source_sgg=codes, receptor_sgg=codes[::-1], distance_km=[10., 10.],
        bearing_deg=[90., 270.], adjacent=[False, False]))
    inputs = PlanningInputs(codes, {'response_model': 'synthetic-road-test'}, capss, edges)
    draft = new_draft('emissions', codes[0], project_kind='short_term')
    draft.update(start='2025-01-01', end='2025-01-07', year=2025, b_enabled=True)
    for plan, compliance in (('A', .8), ('B', .7)):
        draft['plans'][plan] = [asdict(PolicyScenario('vehicle_restriction', (codes[0],),
            draft['start'], draft['end'], 50., effect_mode='temporary',
            compliance_fraction=compliance, target_group='synthetic fleet'))]
    draft['road_comparison'] = defaults(draft)
    draft['road_comparison']['compliance'] = {'A': [.7, .8, .9], 'B': [.4, .7, 1.]}
    return draft, inputs


def local(calc, plan='A'):
    return next(r for r in calc['records'] if r['plan'] == plan and r['region'] == calc['input']['region'])


def test_uniform_road_only_hand_calculation_and_no_mutation(road_case):
    draft, inputs = road_case
    original = inputs.capss.copy(deep=True)
    request = deepcopy(draft)
    calc = evaluate_plan(draft, inputs)
    assert local(calc)['reference_emission_tonnes'] == pytest.approx(70.)
    assert local(calc)['reduction_tonnes'] == pytest.approx(28.)
    assert local(calc, 'B')['reduction_tonnes'] == pytest.approx(24.5)
    cases = calc['road_analysis']['cases']
    assert [(r['a_reduction_tonnes'], r['b_reduction_tonnes']) for r in cases] == pytest.approx([(24.5, 14.), (28., 24.5), (31.5, 35.)])
    assert calc['road_analysis']['ranking_changes']
    assert calc['road_analysis']['break_even']['b_compliance'] == pytest.approx(.8)
    assert calc['policy_effect_validated'] is False
    assert draft == request
    pd.testing.assert_frame_equal(inputs.capss, original)


@pytest.mark.parametrize('year,days', [(2024, 366), (2025, 365)])
def test_complete_year_mass_conservation_calendar_and_holiday(road_case, year, days):
    draft, inputs = road_case
    draft.update(start=f'{year}-02-28', end=f'{year}-03-03', year=year)
    profile = draft['road_comparison']['profile']
    profile.update(mode='calendar', weekday=1., weekend=.5, holiday=.25,
                   holidays=[f'{year}-01-01'], months=[2.] + [1.] * 11)
    weights = activity_weights(draft)
    assert len(weights) == days
    assert weights.sum() == pytest.approx(1.)
    expected_raw = [(.25 if day.strftime('%Y-%m-%d') == f'{year}-01-01' else 1. if day.weekday() < 5 else .5)
                    * (2 if day.month == 1 else 1) for day in weights.index]
    assert weights.iloc[0] == pytest.approx(expected_raw[0] / sum(expected_raw))
    road = inputs.capss.loc[inputs.capss.sector.eq(SECTOR)]
    frames = list(simulate_project(road, inputs.edges, inputs.codes, [], f'{year}-01-01', f'{year}-12-31',
        2023, annual_weights=weights))
    frame = pd.concat(frames)
    assert frame.loc[frame.sgg_code.eq(inputs.codes[0]), 'reference_emission_tonnes'].sum() == pytest.approx(3650.)
    assert weights.loc[draft['start']:draft['end']].sum() < .02


def test_partial_period_activity_and_policy_calendar_are_separate(road_case):
    draft, inputs = road_case
    profile = draft['road_comparison']['profile']
    profile.update(mode='calendar', weekday=1., weekend=.5, holiday=.25, holidays=['2025-01-01'])
    # 2025 has 261 weekdays, 104 weekend days; one weekday is replaced by a holiday.
    denominator = 260 + 104 * .5 + .25
    calc = evaluate_plan(draft, inputs)
    expected = 3650 * (4 + 2 * .5 + .25) / denominator
    assert local(calc)['reference_emission_tonnes'] == pytest.approx(expected)
    assert local(calc)['reduction_tonnes'] == pytest.approx(expected * .5 * .8)
    assert local(calc)['scheduled_days'] == 7
    assert calc['series'][0]['reference_emission_tonnes'] == pytest.approx(3650 * .25 / denominator)


def test_reference_controls_weaker_plan_and_year_boundary(road_case):
    draft, inputs = road_case
    draft.update(start='2024-12-29', end='2025-01-04', year=2024, reference_mode='planned', activity=2., factor=-1.)
    for plan, compliance in (('A', .8), ('B', .7), ('reference', .9)):
        draft['plans'][plan] = [asdict(PolicyScenario('vehicle_restriction', (draft['region'],),
            draft['start'], draft['end'], 50., effect_mode='temporary', compliance_fraction=compliance, target_group='synthetic'))]
    calc = evaluate_plan(draft, inputs)
    factor = 1.02 * .99
    mass = 3650 * (3 / 366 * factor + 4 / 365 * factor**2)
    assert local(calc)['reference_emission_tonnes'] == pytest.approx(mass * (1 - .5 * .9))
    assert local(calc)['reduction_tonnes'] == pytest.approx(mass * .5 * (.8 - .9))
    assert local(calc)['reduction_tonnes'] < 0
    assert [r['year'] for r in calc['road_analysis']['annual_checks']] == [2024, 2025]
    assert calc['road_analysis']['break_even']['b_compliance'] == pytest.approx(.8)


@pytest.mark.parametrize('a,b,status,crossing', [(0., .7, 'crossing', 0.), (1., .7, 'crossing', 1.),
    (.8, 0., 'no_crossing', None), (0., 0., 'all_tied', None)])
def test_break_even_boundaries_and_zero_activity(road_case, a, b, status, crossing):
    draft, inputs = road_case
    draft['plans']['A'][0]['compliance_fraction'] = a
    draft['plans']['B'][0]['activity_reduction_fraction'] = 0. if b == 0 else 1.
    draft['road_comparison'] = defaults(draft)
    result = evaluate_plan(draft, inputs)['road_analysis']['break_even']
    assert result['status'] == status
    assert result['b_compliance'] == crossing


def test_break_even_outside_range_and_different_schedules(road_case):
    draft, inputs = road_case
    draft['plans']['B'][0]['active_dates'] = ['2025-01-01']
    result = evaluate_plan(draft, inputs)['road_analysis']['break_even']
    assert result['status'] == 'outside_range'
    assert result['b_compliance'] is None
    assert result['required_b_compliance'] == pytest.approx(5.6)


@pytest.mark.parametrize('fault', ['kind', 'pollutant', 'disabled_b', 'foreign_region', 'industry',
    'two_measures', 'missing_b', 'base_mismatch', 'unordered', 'nan', 'empty_source', 'duplicate_holiday', 'foreign_year', 'zero_profile', 'boolean'])
def test_reject_unsupported_or_invalid_inputs(road_case, fault):
    draft, inputs = road_case
    profile = draft['road_comparison']['profile']
    if fault == 'kind': draft['project_kind'] = 'long_term'
    elif fault == 'pollutant': draft['pollutant'] = 'SOx'
    elif fault == 'disabled_b': draft['b_enabled'] = False
    elif fault == 'foreign_region': draft['plans']['B'][0]['targets'] = [inputs.codes[1]]
    elif fault == 'industry': draft['plans']['B'][0]['policy_type'] = 'industrial_control'
    elif fault == 'two_measures': draft['plans']['B'] *= 2
    elif fault == 'missing_b': draft['plans']['B'] = []
    elif fault == 'base_mismatch': draft['road_comparison']['compliance']['A'][1] = .75
    elif fault == 'unordered': draft['road_comparison']['compliance']['A'][0] = .9
    elif fault == 'nan': profile['months'][0] = float('nan')
    elif fault == 'empty_source': profile['source'] = ' '
    elif fault == 'duplicate_holiday': profile['holidays'] = ['2025-01-01'] * 2
    elif fault == 'foreign_year': profile['holidays'] = ['2026-01-01']
    elif fault == 'boolean': profile['weekday'] = True
    else: profile.update(mode='calendar', months=[0.] * 12)
    with pytest.raises(ValueError): validate_draft(draft, inputs.codes, [])


@pytest.mark.parametrize('amount', [None, float('nan'), -1.])
def test_missing_or_negative_selected_inventory_is_not_zero(road_case, amount):
    draft, inputs = road_case
    capss = inputs.capss.copy()
    capss.loc[0, 'nox_tpy'] = amount
    with pytest.raises(ValueError, match='완전한'):
        evaluate_plan(draft, replace(inputs, capss=capss))


def test_replay_hashes_and_stale_assumptions(road_case):
    draft, inputs = road_case
    calc = evaluate_plan(draft, inputs)
    document = make_document(draft, calc)
    restored, legacy = parse_document(dumps(document), inputs.codes, [])
    assert not legacy and dumps(restored) == dumps(document)
    changed = deepcopy(draft)
    changed['road_comparison']['profile']['weekend'] = .2
    assert is_stale(calc, changed, inputs.versions)
    tampered = deepcopy(document)
    tampered['calculation']['road_analysis']['cases'][0]['preferred'] = 'B'
    with pytest.raises(ValueError): parse_document(dumps(tampered), inputs.codes, [])
    tampered['calculation']['road_analysis_hash'] = fingerprint(tampered['calculation']['road_analysis'])
    with pytest.raises(ValueError, match='가정별'): parse_document(dumps(tampered), inputs.codes, [])
    del document['calculation']['road_analysis']
    with pytest.raises(ValueError): parse_document(dumps(document), inputs.codes, [])


def test_saved_reports_and_daily_exports_use_same_scope_and_weights(road_case, tmp_path):
    draft, inputs = road_case
    profile = draft['road_comparison']['profile']
    profile.update(mode='calendar', holidays=['2025-01-01'], source='<script>untrusted</script>')
    calc = evaluate_plan(draft, inputs)
    for html in (report_html(calc, {}), detailed_report_html(calc, {})):
        assert '도로이동 NOx A/B 분석' in html and '80.00%' in html
        assert '<svg' in html and '&lt;script&gt;' in html and '<script>untrusted</script>' not in html
        assert '연간 자료를 균등 배분한 가정 기반 결과입니다.' not in html
    series = pd.read_csv(io.BytesIO(project_series_csv(calc)))
    assert set(series.source_sector) == {SECTOR}
    assert series.activity_annual_fraction.sum() < .1
    assert series.loc[series.plan.eq('A'), 'reduction_tonnes'].sum() == pytest.approx(local(calc)['reduction_tonnes'])
    regional = pd.read_csv(io.BytesIO(regional_results_csv(calc, {})))
    assert set(regional.source_sector) == {SECTOR}
    sensitivity = pd.read_csv(io.BytesIO(sensitivity_csv(calc)))
    assert list(sensitivity.case) == ['low', 'base', 'high']
    destination = tmp_path / 'road-daily.csv'
    export_daily_csv(calc, inputs, destination, {})
    ledger = pd.read_csv(destination, dtype={'region': str})
    assert set(ledger.source_sector) == {SECTOR}
    for row in calc['records']:
        rows = ledger.loc[ledger.region.eq(row['region']) & ledger.plan.eq(row['plan'])]
        assert rows.reduction_tonnes.sum() == pytest.approx(row['reduction_tonnes'])
        assert rows.reference_emission_tonnes.sum() == pytest.approx(row['reference_emission_tonnes'])
    archive = daily_download(calc, inputs, {}, SimpleNamespace(output_path=lambda name: tmp_path / name))
    with ZipFile(io.BytesIO(archive['data'])) as bundle:
        metadata = json.loads(bundle.read('calculation.json'))
        assert metadata['road_analysis'] == calc['road_analysis']
        assert metadata['road_analysis_hash'] == fingerprint(metadata['road_analysis'])
        assert bundle.read('clicomap-daily.csv') == destination.read_bytes()


def test_opt_out_preserves_original_inventory_and_shape(road_case):
    draft, inputs = road_case
    del draft['road_comparison']
    calc = evaluate_plan(draft, inputs)
    assert 'road_analysis' not in calc and 'road_analysis_hash' not in calc
    assert local(calc)['reference_emission_tonnes'] == pytest.approx((3650 + 999999) * 7 / 365)
    assert local(calc)['reduction_tonnes'] == pytest.approx(28.)
