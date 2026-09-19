"""User journeys with synthetic inventories; never policy-effect validation."""
from copy import deepcopy
from datetime import date
from pathlib import Path
import json

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
from clicomap.dashboard import planning_data as data, planning_calculation as calculation
from clicomap.dashboard.plan_document import (dumps, fingerprint, is_stale, make_document, new_draft,
    parse_document, report_html, research_comparisons, snapshot, validate_draft)
from clicomap.scenarios.response_curve import RegionalResponseCurve


@pytest.fixture
def curve():
    return RegionalResponseCurve(dict(
        schema_version='regional_response_curve_research_v1', bundle_id='test_curve',
        source_region_id='44', source_sector='Industry', pollutant_mode='source_model_sector_bundle',
        period='source_model_representative_four_months', construction_reductions=[0., .1, .2, .3],
        receptor_ids=['11', '26', '44'], receptor_names=['서울특별시', '부산광역시', '충청남도'],
        delta_ug_m3=[[0, -.04, -.085, -.13], [0, -.01, -.02, -.03], [0, -.14, -.30, -.48]],
        production_enabled=False, validation={'interpolation_targets_passed': True,
        'max_abs_error_by_receptor_ug_m3': {'11': .001, '26': .001, '44': .001}},
        coverage_fraction_by_receptor={'11': 1., '26': 1., '44': 1.}, decision_difference_ug_m3=.5,
        geography={'boundary_sha256': 'test_boundary'}, conditions=['Test-only representative four months']
    ))


@pytest.fixture
def app(monkeypatch, curve):
    geo = data.load_geography().iloc[:3].copy()
    codes = geo.sgg_code.tolist()
    capss = pd.DataFrame({'sgg_code': codes, 'sector': ['도로이동오염원'] * 3,
                         'year': [2023] * 3, 'nox_tpy': [100., 200., 300.], 'sox_tpy': [10., 20., 30.]})
    capss = pd.concat([capss, capss.assign(sector='제조업 연소')], ignore_index=True)
    pairs = [(a, b) for a in codes for b in codes if a != b]
    edges = pd.DataFrame(pairs, columns=['source_sgg', 'receptor_sgg']).assign(distance_km=10., bearing_deg=90., adjacent=False)
    monkeypatch.setattr(data, 'load_geography', lambda: geo)
    monkeypatch.setattr(data, 'observed_context', lambda _: pd.DataFrame())
    monkeypatch.setattr(data, 'load_curve', lambda: curve)
    monkeypatch.setattr(data, 'load_inputs', lambda: (geo, capss, edges, None))
    calculation.calculate_emissions.clear()
    calculation.calculate_project.clear()
    instance = AppTest.from_file(str(ROOT / 'clicomap' / 'app.py'), default_timeout=90)
    instance.session_state['planning_active_mode'] = 'research'
    return instance.run()


def doc(app, mode='research'):
    assert not app.exception
    return app.session_state['planning_documents'][mode]


def value(app, plan='A', mode='research'):
    d = doc(app, mode)
    region = d['calculation']['input']['region']
    row = next(r for r in d['calculation']['records'] if r['region'] == region and r['plan'] == plan)
    return row['delta_pm25' if mode == 'research' else 'delta_emission_tpy']


def emissions(app):
    # Keep testing the original annual/custom editor via a loaded legacy plan.
    if 'emissions' not in app.session_state['planning_documents']:
        app.session_state['planning_documents']['emissions'] = make_document(new_draft('emissions', data.load_geography().sgg_code.iloc[0]))
        app.session_state['planning_pending_import'] = 'emissions'
        app.run()
    else:
        app.radio(key='pw_mode').set_value('emissions').run()
    assert not app.exception
    return app


def add_policy(app):
    app.slider(key='rp_reduction').set_value(20.).run()
    app.slider(key='rp_coverage').set_value(100.).run()
    app.button(key='rp_submit').click().run()
    assert not app.exception


def test_research_first_comparison_b_copy_and_stale_results(app):
    assert app.radio(key='view_mode').value == 'Scenario'
    assert app.radio(key='pw_mode').value == 'research'
    assert not app.metric and doc(app)['calculation'] is None
    app.number_input(key='pw_rate_A').set_value(10.).run()
    app.button(key='pw_copy_b').click().run()
    assert app.number_input(key='pw_rate_B').value == 10.
    app.number_input(key='pw_rate_B').set_value(30.).run()
    app.button(key='pw_calculate').click().run()
    assert value(app) == pytest.approx(-.14)
    assert value(app, 'B') == pytest.approx(-.48)
    assert any('우열 판단 어려움' in i.value for i in app.info)
    before = deepcopy(doc(app)['calculation'])
    app.number_input(key='pw_rate_A').set_value(20.).run()
    assert doc(app)['calculation'] == before
    assert any('이전 계산 결과' in w.value for w in app.warning)
    assert is_stale(before, doc(app)['draft'], before['versions'])
    app.button(key='pw_calculate').click().run()
    assert value(app) == pytest.approx(-.30)


def test_reference_copy_zero_then_weaker_plan_and_region_change(app):
    app.selectbox(key='pw_reference_mode').set_value('planned').run()
    app.number_input(key='pw_rate_reference').set_value(20.).run()
    app.button(key='pw_copy_reference').click().run()
    app.button(key='pw_calculate').click().run()
    assert value(app) == 0
    app.number_input(key='pw_rate_A').set_value(10.).run()
    app.button(key='pw_calculate').click().run()
    assert value(app) == pytest.approx(.16)
    app.selectbox(key='pw_region').set_value('11').run()
    assert doc(app)['calculation']['input']['region'] == '44'
    assert app.number_input(key='pw_rate_A').value == 10.
    app.button(key='pw_calculate').click().run()
    assert value(app) == pytest.approx(.045)


def test_workflow_switch_preserves_each_plan_and_calculation(app):
    app.number_input(key='pw_rate_A').set_value(13.).run()
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app))
    emissions(app)
    add_policy(app)
    assert len(doc(app, 'emissions')['draft']['plans']['A']) == 1
    app.radio(key='pw_mode').set_value('research').run()
    assert doc(app) == before
    app.radio(key='pw_mode').set_value('emissions').run()
    assert len(doc(app, 'emissions')['draft']['plans']['A']) == 1


def test_emission_zero_defaults_add_copy_edit_and_annual_mean(app):
    emissions(app)
    assert app.selectbox(key='pw_period_mode').value == 'annual'
    app.button(key='rp_submit').click().run()
    assert not doc(app, 'emissions')['draft']['plans']['A']
    assert any('0보다 크게' in e.value for e in app.error)
    add_policy(app)
    assert doc(app, 'emissions')['calculation'] is None
    app.button(key='pw_calculate').click().run()
    assert value(app, mode='emissions') == pytest.approx(-20)
    assert any('농도 변화는 아직 산출' in i.value for i in app.info)
    app.button(key='pw_copy_b').click().run()
    assert app.session_state['regional_policies_b'] == app.session_state['regional_policies']
    app.button(key='edit_regional_policies_b_0').click().run()
    app.slider(key='rp_reduction').set_value(40.).run()
    assert app.button(key='pw_calculate').disabled
    app.button(key='rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    assert value(app, 'B', 'emissions') == pytest.approx(-40)
    assert app.session_state['regional_policies'][0]['reduction_pct'] == 20


def test_invalid_policy_does_not_mutate_and_unaffected_species_is_zero(app):
    emissions(app)
    add_policy(app)
    app.button(key='rp_submit').click().run()
    assert len(app.session_state['regional_policies']) == 1
    assert any('이미 있습니다' in e.value for e in app.error)
    app.button(key='edit_regional_policies_0').click().run()
    app.date_input(key='rp_start').set_value(date(2023, 1, 1)).run()
    app.button(key='rp_submit').click().run()
    assert app.session_state['regional_policies'][0]['start_date'] != '2023-01-01'
    next(b for b in app.button if b.label == '수정 취소').click().run()
    app.selectbox(key='pw_pollutant').set_value('SOx').run()
    app.button(key='pw_calculate').click().run()
    assert value(app, mode='emissions') == 0


def test_region_change_does_not_retarget_and_reference_change_requires_recompute(app):
    emissions(app)
    add_policy(app)
    target = app.session_state['regional_policies'][0]['targets'][0]
    new_region = data.load_geography().sgg_code.iloc[1]
    app.selectbox(key='pw_region').set_value(new_region).run()
    assert app.session_state['regional_policies'][0]['targets'][0] == target
    app.button(key='pw_calculate').click().run()
    assert value(app, mode='emissions') == 0
    app.selectbox(key='pw_reference_mode').set_value('planned').run()
    app.selectbox(key='rp_package').set_value('regional_reference_policies').run()
    app.button(key='rp_submit').click().run()
    app.button(key='pw_copy_reference').click().run()
    app.button(key='pw_calculate').click().run()
    assert all(r['delta_emission_tpy'] == 0 for r in doc(app, 'emissions')['calculation']['records'])


def test_file_roundtrip_restores_draft_and_snapshot_in_new_session(app, curve):
    app.number_input(key='pw_rate_A').set_value(10.).run()
    app.button(key='pw_calculate').click().run()
    app.number_input(key='pw_rate_A').set_value(20.).run()
    saved, legacy = parse_document(dumps(doc(app)), data.load_geography().sgg_code.tolist(), curve.bundle['receptor_ids'])
    assert not legacy and saved['draft']['reductions']['A'] == 20
    assert saved['calculation']['input']['reductions']['A'] == 10
    fresh = AppTest.from_file(str(ROOT / 'clicomap' / 'app.py'), default_timeout=90)
    fresh.session_state['planning_documents'] = {'research': saved}
    fresh.session_state['planning_pending_import'] = 'research'
    fresh.run()
    assert not fresh.exception
    assert fresh.number_input(key='pw_rate_A').value == 20
    assert any('이전 계산 결과' in w.value for w in fresh.warning)
    fresh.button(key='pw_calculate').click().run()
    assert value(fresh) == pytest.approx(-.30)


def test_hide_b_then_show_does_not_crash_result_selector(app):
    app.button(key='pw_copy_b').click().run()
    app.button(key='pw_calculate').click().run()
    app.radio(key='pw_detail_plan').set_value('B').run()
    app.button(key='pw_hide_b').click().run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception and len(app.metric) == 1


def test_hidden_reference_and_b_values_survive_unrelated_edits(app):
    app.selectbox(key='pw_reference_mode').set_value('planned').run()
    app.number_input(key='pw_rate_reference').set_value(10.).run()
    app.button(key='pw_copy_b').click().run()
    app.number_input(key='pw_rate_B').set_value(25.).run()
    app.button(key='pw_hide_b').click().run()
    app.selectbox(key='pw_reference_mode').set_value('none').run()
    app.text_input(key='pw_name').set_value('숨긴 입력 보존').run()
    app.run()
    assert doc(app)['draft']['reductions']['B'] == 25
    app.selectbox(key='pw_reference_mode').set_value('planned').run()
    assert app.number_input(key='pw_rate_reference').value == 10


def test_top_navigation_restores_active_workflow(app):
    emissions(app)
    add_policy(app)
    app.radio(key='view_mode').set_value('Historical').run()
    assert not app.exception
    app.radio(key='view_mode').set_value('Scenario').run()
    assert app.radio(key='pw_mode').value == 'emissions'
    assert len(doc(app, 'emissions')['draft']['plans']['A']) == 1


def test_missing_curve_keeps_emission_route_available(app, monkeypatch):
    monkeypatch.setattr(data, 'load_curve', lambda: None)
    app.run()
    assert not app.exception
    assert any('준비되지 않았습니다' in i.value for i in app.info)
    emissions(app)
    assert not app.exception


def test_invalid_period_keeps_last_snapshot(app):
    emissions(app)
    app.button(key='pw_calculate').click().run()
    before = deepcopy(doc(app, 'emissions')['calculation'])
    app.selectbox(key='pw_period_mode').set_value('custom').run()
    app.date_input(key='pw_start_date').set_value(date(2026, 8, 1)).run()
    app.date_input(key='pw_end_date').set_value(date(2026, 1, 1)).run()
    app.button(key='pw_calculate').click().run()
    assert app.error and doc(app, 'emissions')['calculation'] == before


def test_document_rejects_unknown_versions_nonfinite_bad_regions_and_partial_results(curve):
    d = new_draft('research', '44')
    document = make_document(d)
    with pytest.raises(ValueError, match='버전'):
        parse_document(json.dumps({**document, 'schema_version': 999}), ['11110'], curve.bundle['receptor_ids'])
    for mutation in ({'region': '999'}, {'reductions': {'A': float('nan'), 'B': 0, 'reference': 0}}, {'year': True}):
        bad = make_document({**d, **mutation})
        with pytest.raises(ValueError):
            parse_document(json.dumps(bad), ['11110'], curve.bundle['receptor_ids'])
    calc = snapshot(d, {'response_model': 'test'}, research_comparisons(d, curve), curve.bundle['conditions'])
    calc['records'] = []
    with pytest.raises(ValueError, match='내 지역'):
        parse_document(dumps(make_document(d, calc)), ['11110'], curve.bundle['receptor_ids'])


def test_v3_migration_preserves_complete_packages_and_custom_period(curve):
    old = dict(schema_version=3, policies=[], reference_policies=[], base_year=2023,
               evaluation_date='2026-09-13', evaluation_period={'start': '2026-09-01', 'end': '2026-09-30'},
               pollutant='SOx', sensitivity=[0., .001, .002], max_km=200., decay_km=80., spillover_ratio=.4,
               reference_pathway={'activity_growth_pct': 2., 'emission_factor_growth_pct': -1.})
    converted, legacy = parse_document(json.dumps(old), ['11110'], curve.bundle['receptor_ids'])
    d = converted['draft']
    assert legacy and d['start'] == '2026-09-01' and d['end'] == '2026-09-30'
    assert d['pollutant'] == 'SOx' and d['activity'] == 2 and d['sensitivity'] == [0, .001, .002]
    assert converted['calculation'] is None


def test_report_escapes_input_and_uses_only_calculated_snapshot(curve):
    d = new_draft('research', '44')
    d['name'] = '<script>alert(1)</script>'
    d['reductions']['A'] = 20
    calc = snapshot(d, {'response_model': 'test'}, research_comparisons(d, curve), curve.bundle['conditions'])
    d['reductions']['A'] = 30
    html = report_html(calc, {'44': '충청남도'})
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert '-0.3' in html and '대표 4개월' in html
    assert is_stale(calc, d, calc['versions'])
    assert is_stale(calc, calc['input'], {'response_model': 'changed'})


def test_change_wording_keeps_small_changes_unknown_and_zero_separate():
    from clicomap.dashboard.policy_presentation import change_label
    assert change_label(np.nan) == '자료 부족'
    assert change_label(0) == '변화 없음'
    assert '0.001' in change_label(-.001)
    assert '감소' in change_label(-20) and '증가' in change_label(20)


@pytest.mark.parametrize('with_b', [False, True])
@pytest.mark.parametrize('start,end,with_weather', [
    ('2024-02-26', '2024-03-04', False),  # Leap day, temporary operation and a ramp.
    ('2024-12-28', '2025-01-04', False),  # Two different annual pathway factors.
    ('2024-02-26', '2024-03-04', True),   # Daily wind path remains the original engine.
])
def test_period_grouping_matches_original_daily_engine(start, end, with_weather, with_b):
    from dataclasses import asdict
    from clicomap.scenarios.assessment import ReferencePathway, simulate_period
    from clicomap.scenarios.regional import PolicyScenario
    codes = ['11110', '11140']
    capss = pd.DataFrame({'sgg_code': codes * 2, 'sector': ['도로이동오염원'] * 2 + ['제조업 연소'] * 2,
                         'year': [2023] * 4, 'nox_tpy': [100., np.nan, 200., 300.]})
    edges = pd.DataFrame({'source_sgg': codes, 'receptor_sgg': codes[::-1],
                          'distance_km': [10., 10.], 'bearing_deg': [90., 270.], 'adjacent': [False, False]})
    policies = [PolicyScenario('ev_transition', ('11110',), '2024-02-28', '2024-12-31', 20., ramp_months=1, pollutants=('NOx',)),
                PolicyScenario('industrial_control', ('11110',), '2024-02-27', '2024-03-02', 30., effect_mode='temporary', pollutants=('NOx',))]
    references = [PolicyScenario('ev_transition', ('11110',), '2024-01-01', '2024-12-31', 10., pollutants=('NOx',))]
    weather = pd.DataFrame({'sgg_code': codes, 'date': [pd.Timestamp('2024-03-01')] * 2,
                            'u10_ms': [2., 2.], 'v10_ms': [0., 0.]}) if with_weather else None
    d = new_draft('emissions', codes[0])
    d.update(period_mode='custom', start=start, end=end, activity=2., factor=-1., reference_mode='planned')
    d['plans'].update(A=[asdict(p) for p in policies], reference=[asdict(p) for p in references])
    d['b_enabled'] = with_b
    d['plans']['B'] = [asdict(references[0])]
    actual = pd.DataFrame(calculation.calculate_emissions(dumps(d), dumps({'test_case': [start, end, with_weather, with_b]}), capss, edges, weather, codes))
    fields = ['reference_emission_tpy', 'scenario_emission_tpy', 'delta_emission_tpy', 'neighbor_emission_exposure_tpy']
    for plan in ('A', 'B') if with_b else ('A',):
        daily, _ = simulate_period(capss, edges, codes, policies if plan == 'A' else references, start, end, 2023, 'NOx', references,
                                   ReferencePathway(2., -1.), weather, background_case=d['background'])
        expected = daily.groupby('sgg_code')[fields].mean()
        rows = actual.loc[actual.plan.eq(plan)].set_index('region')
        np.testing.assert_allclose(rows.loc[codes, fields].to_numpy(dtype=float), expected.loc[codes].to_numpy(), rtol=1e-12, atol=1e-12, equal_nan=True)
        np.testing.assert_allclose(rows.weather_fallback_fraction, daily.groupby('sgg_code').weather_fallback.mean())
        assert pd.isna(rows.loc['11140', 'reference_emission_tpy'])
