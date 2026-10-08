"""Independent mass arithmetic and saved contract checks, not field validation."""
from copy import deepcopy
from dataclasses import asdict, replace
import pandas as pd
import pytest
from clicomap.data_access.emission_inventory import SPECIES
from clicomap.scenarios.regional import PolicyScenario, POLICY_SECTORS, _PreparedInventory, simulate_regional
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.drafts import new_draft
from clicomap.planning.multi_species import defaults, annual_weights, joint_model_request, sync_profiles
from clicomap.planning.service import evaluate_plan
from clicomap.planning.documents import make_document, parse_document, dumps, fingerprint, is_stale
from clicomap.planning.state import copy_alternative
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html
from clicomap.reporting.multi_species import ledger_csv
from clicomap.planning.impact import model_request
from clicomap.planning.daily_export import export_daily_csv


@pytest.fixture
def case():
    d = new_draft('emissions', '11110', project_kind='short_term')
    d.update(year=2024, start='2024-01-06', end='2024-01-07', b_enabled=True)
    p = PolicyScenario('industrial_control', ('11110',), d['start'], d['end'], 20., effect_mode='temporary')
    d['plans']['A'] = [asdict(p)]
    d['plans']['B'] = [asdict(replace(p, reduction_pct=10.))]
    d['multi_species'] = defaults(d)
    for plan in ('A', 'B'):
        effects = d['multi_species']['profiles'][plan][0]['species']
        effects['NOx'].update(emission_share=.4, control_efficiency=.5, source='synthetic emission-weighted cohort')
        effects['SOx'].update(status='unaffected', source='synthetic unchanged SOx')
    frame = pd.DataFrame([dict(sgg_code='11110', year=2023, sector=s,
        **{col: (3660. if sp == 'NOx' else 366.) for sp, col in SPECIES.items()})
        for s in POLICY_SECTORS['industrial_control']])
    edges = pd.DataFrame([dict(source_sgg='11110', receptor_sgg='11140', distance_km=10., bearing_deg=90., adjacent=False)])
    inputs = PlanningInputs(('11110', '11140'), {'response_model': 'synthetic'}, frame, edges)
    return d, inputs


def summary(calc, species, plan='A'):
    return next(r for r in calc['emission_analysis']['summary'] if r['pollutant'] == species and r['plan'] == plan)


def test_species_differ_primary_and_mass_ledger_share_the_same_calculation(case):
    d, inputs = case
    before = deepcopy(d); stock = inputs.capss.copy(deep=True)
    c = evaluate_plan(d, inputs)
    # 3 sources x 10 tonnes/day x 2 days x 20% x 40% x 50%.
    assert summary(c, 'NOx')['reduction_tonnes'] == pytest.approx(2.4)
    assert summary(c, 'NOx', 'B')['reduction_tonnes'] == pytest.approx(1.2)
    assert summary(c, 'SOx')['reduction_tonnes'] == 0.
    assert summary(c, 'PM2.5')['reduction_tonnes'] is None
    assert c['records'][0]['reduction_tonnes'] == summary(c, 'NOx')['reduction_tonnes']
    assert c['records'][0]['neighbor_emission_exposure_tpy'] is None
    assert c['records'][0]['delta_pm25'] is None and c['policy_effect_validated'] is False
    assert d == before; pd.testing.assert_frame_equal(stock, inputs.capss)


def test_unselected_species_is_unassessed_until_explicitly_decided(case):
    d, inputs = case
    d['plans']['A'][0]['pollutants'] = ('NOx',)
    d['pollutant'] = 'SOx'
    d['multi_species'] = defaults(d)
    assert d['multi_species']['profiles']['A'][0]['species']['SOx']['status'] == 'unassessed'
    c = evaluate_plan(d, inputs)
    assert summary(c, 'SOx')['reduction_tonnes'] is None


def test_calendar_full_year_conservation_leap_holiday_and_sector_patterns(case):
    d, inputs = case
    profiles = d['multi_species']['activity']
    p = next(iter(profiles.values()))
    p.update(weekday=1., weekend=.5, holiday=.25, holidays=['2024-01-07'], monthly=[2., *([1.] * 11)])
    w = annual_weights(2024, p)
    assert len(w) == 366 and w.sum() == pytest.approx(1.)
    assert w.loc['2024-01-07'] / w.loc['2024-01-06'] == pytest.approx(.5)
    assert w.loc['2024-01-08'] / w.loc['2024-02-05'] == pytest.approx(2.)
    c = evaluate_plan(d, inputs)
    expected = 3660 * .04 * (w.loc['2024-01-06'] + w.loc['2024-01-07']) + 2 * 3660 * .04 * 2 / 366
    assert summary(c, 'NOx')['reduction_tonnes'] == pytest.approx(expected)
    assert sum(r['annual_weight'] for r in c['emission_analysis']['ledger'] if r['plan'] == 'A' and r['sector'] == next(iter(profiles)) and r['pollutant'] == 'NOx') < 1.


def test_missing_controlled_sector_rejected_common_scalar_prepared_and_service(case):
    d, inputs = case
    incomplete = inputs.capss.iloc[:1]
    p = PolicyScenario(**d['plans']['A'][0])
    with pytest.raises(ValueError, match='부문'):
        evaluate_plan(d, replace(inputs, capss=incomplete))
    with pytest.raises(ValueError, match='baseline'):
        _PreparedInventory(incomplete, inputs.codes, 2023, 'NOx').delta([p], d['start'], 1.)
    with pytest.raises(ValueError, match='baseline'):
        simulate_regional(incomplete, inputs.edges, inputs.codes, [p], d['start'], 2023)
    d.pop('multi_species')
    with pytest.raises(ValueError, match='부문'):
        evaluate_plan(d, replace(inputs, capss=incomplete))


def test_missing_species_is_not_zero_and_all_nine_in_joint_request(case):
    d, inputs = case
    d['multi_species']['profiles']['A'][0]['species']['CO'].update(status='estimated', emission_share=1., control_efficiency=1., source='synthetic assumption')
    c = evaluate_plan(d, replace(inputs, capss=inputs.capss.drop(columns=['co_tpy', 'pm10_tpy'])))
    assert summary(c, 'CO')['reduction_tonnes'] is None
    assert summary(c, 'CO')['missing_inventory_rows'] == 6
    r = model_request(c)
    assert r == joint_model_request(c) and set(r['species']) == set(SPECIES)
    assert r['runnable'] is False and r['concentration_response'] is None
    assert '배출 재고 누락' in r['blockers'] and r['ledger'] == c['emission_analysis']['ledger']


def test_policy_edit_invalidates_evidence_and_copy_is_deep(case):
    d, _ = case
    copied = copy_alternative(d, 'A', 'B')
    assert copied['multi_species']['profiles']['B'] == d['multi_species']['profiles']['A']
    copied['multi_species']['profiles']['B'][0]['species']['NOx']['source'] = 'changed'
    assert d['multi_species']['profiles']['A'][0]['species']['NOx']['source'] != 'changed'
    old = deepcopy(d['multi_species'])
    d['plans']['A'][0]['reduction_pct'] = 33.
    with pytest.raises(ValueError, match='정책이 바뀌'):
        evaluate_plan(d, case[1])
    synced = sync_profiles(d, old)
    assert synced['profiles']['A'][0]['species']['NOx']['emission_share'] == 1.
    assert synced['profiles']['B'] == old['profiles']['B']


def test_overlap_requires_explicit_assumption_and_never_adds_chemical_response(case):
    d, inputs = case
    other = deepcopy(d['plans']['A'][0]); other['reduction_pct'] = 30.
    d['plans']['A'].append(other); d['multi_species'] = defaults(d)
    with pytest.raises(ValueError, match='겹칩니다'):
        evaluate_plan(d, inputs)
    d['multi_species']['overlap'] = 'sequential_assumption'
    c = evaluate_plan(d, inputs)
    assert summary(c, 'NOx')['reduction_tonnes'] == pytest.approx(60 * (1 - .8 * .7))
    assert len(c['emission_analysis']['overlaps']) == 1
    assert c['records'][0]['delta_pm25'] is None


def test_identical_ab_reference_and_swap_sign(case):
    d, inputs = case
    d = copy_alternative(d, 'A', 'B')
    c = evaluate_plan(d, inputs)
    assert summary(c, 'NOx')['reduction_tonnes'] == summary(c, 'NOx', 'B')['reduction_tonnes']
    d['reference_mode'] = 'planned'; d['plans']['reference'] = deepcopy(d['plans']['A'])
    d['multi_species']['profiles']['reference'] = deepcopy(d['multi_species']['profiles']['A'])
    assert summary(evaluate_plan(d, inputs), 'NOx')['reduction_tonnes'] == 0.


def test_saved_round_trip_recomputed_ledger_primary_consistency_and_stale(case, tmp_path):
    d, inputs = case
    c = evaluate_plan(d, inputs)
    document = make_document(d, c)
    assert dumps(parse_document(dumps(document), inputs.codes, [])[0]) == dumps(document)
    tampered = deepcopy(document)
    a = tampered['calculation']['emission_analysis']; a['ledger'][0]['reduction_tonnes'] = 123.
    tampered['calculation']['emission_analysis_hash'] = fingerprint(a)
    with pytest.raises(ValueError, match='원장'):
        parse_document(dumps(tampered), inputs.codes, [])
    changed = deepcopy(d); changed['multi_species']['activity'][next(iter(changed['multi_species']['activity']))]['weekday'] = .8
    assert is_stale(c, changed, inputs.versions)
    with pytest.raises(ValueError, match='다물질'):
        export_daily_csv(c, inputs, tmp_path / 'bad.csv', {})


def test_export_explains_missing_and_escapes_user_evidence(case):
    d, inputs = case
    d['multi_species']['profiles']['A'][0]['species']['NOx']['source'] = '<script>alert(1)</script>'
    c = evaluate_plan(d, inputs)
    for report in (report_html(c, {}), detailed_report_html(c, {})):
        assert '함께 변하는 배출물질' in report and 'PM10' in report
        assert '<script>alert(1)</script>' not in report and '&lt;script&gt;' in report
    out = pd.read_csv(__import__('io').BytesIO(ledger_csv(c)), encoding='utf-8-sig')
    assert set(out.pollutant) == set(SPECIES)
    assert out.loc[out.pollutant.eq('PM2.5'), 'delta_emission_tonnes'].isna().all()


@pytest.mark.parametrize('key', ['assessment', 'road_comparison', 'compound_comparison'])
def test_old_response_and_single_species_analyses_not_silently_reused(case, key):
    d, inputs = case
    if key == 'assessment':
        from clicomap.planning.impact_contract import empty_assessment
        d[key] = empty_assessment()
    elif key == 'road_comparison':
        from clicomap.planning.road_comparison import defaults as road_defaults
        d[key] = road_defaults(d)
    else:
        from clicomap.planning.compound_comparison import defaults as compound_defaults
        d[key] = compound_defaults(d)
    with pytest.raises(ValueError):
        evaluate_plan(d, inputs)
