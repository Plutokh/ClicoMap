"""Absent policy targets are explicit zero effects, never inferred missing data."""
from copy import deepcopy
from dataclasses import replace
import json
import pandas as pd
import pytest

from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.drafts import new_draft, evaluation_window
from clicomap.planning.policy_actions import make_action, missing_baseline, zero_industrial_baseline, no_industrial_target
from clicomap.planning.service import evaluate_plan
from clicomap.planning.documents import make_document, dumps, parse_document
from clicomap.reporting.project_report import report_html
from clicomap.reporting.project_export import regional_results_csv
from clicomap.scenarios.regional import POLICY_SECTORS, PolicyScenario, simulate_regional
from planning_support import doc, certified_absence_context


def case(kind='short_term', no_target=True):
    d = new_draft('emissions', '11110', project_kind=kind)
    d.update(year=2024, end_year=2024, start='2024-01-01', end='2024-01-07')
    start, end = evaluation_window(d)
    d['plans']['A'] = [make_action('industrial_control', 'temporary' if kind == 'short_term' else 'persistent',
        ['11110'], start, end, 'NOx', 40., no_target=no_target)]
    rows = [dict(sgg_code=c, year=2023, sector='도로이동오염원', nox_tpy=366.) for c in ['11110', '11140']]
    edges = pd.DataFrame([dict(source_sgg='11110', receptor_sgg='11140', distance_km=10., bearing_deg=90., adjacent=False)])
    return d, PlanningInputs(('11110', '11140'), {'response_model': 'synthetic'}, pd.DataFrame(rows), edges)


@pytest.mark.parametrize('kind', ['short_term', 'long_term'])
def test_declared_absence_succeeds_with_zero_local_and_neighbor_effect_and_roundtrip(kind):
    d, inputs = case(kind)
    original = deepcopy(d)
    c = evaluate_plan(d, inputs)
    assert all(r['delta_emission_tonnes'] == 0 and r['neighbor_emission_exposure_tpy'] == 0 for r in c['records'])
    assert all(r['delta_pm25'] is None for r in c['records'])
    assert any('사용자 확인으로 대상 비중 0%' in s for s in c['conditions'])
    assert c['policy_effect_validated'] is False
    assert d == original
    document = make_document(d, c)
    restored, legacy = parse_document(dumps(document), inputs.codes, [])
    assert not legacy and restored == json.loads(dumps(document))
    assert '현재 자료의 대상 없음 판정은 아닙니다' in report_html(c, {})
    assert '0.0' in regional_results_csv(c, {}).decode('utf-8-sig')
    # The direct scalar engine also succeeds, independently of service checks.
    frame = simulate_regional(inputs.capss, inputs.edges, inputs.codes,
        [PolicyScenario(**d['plans']['A'][0])], evaluation_window(d)[0], 2023)
    assert frame.delta_emission_tpy.eq(0).all()


def test_no_declaration_still_rejects_missing_and_invalid_industrial_inventory():
    d, inputs = case(no_target=False)
    assert missing_baseline(inputs.capss, ['11110'], 2023, 'industrial_control', 'NOx')
    assert not zero_industrial_baseline(inputs.capss, ['11110'], 2023, 'NOx')
    with pytest.raises(ValueError, match='완전한 배출량'):
        evaluate_plan(d, inputs)
    complete = pd.DataFrame([dict(sgg_code='11110', year=2023, sector=s, nox_tpy=0.) for s in POLICY_SECTORS['industrial_control']])
    assert zero_industrial_baseline(complete, ['11110'], 2023, 'NOx')
    for invalid in [complete.iloc[:2], pd.concat([complete, complete.iloc[:1]]),
                    complete.assign(nox_tpy=float('nan')), complete.assign(nox_tpy=float('inf')),
                    complete.assign(nox_tpy=-1.)]:
        assert missing_baseline(invalid, ['11110'], 2023, 'industrial_control', 'NOx')
        assert not zero_industrial_baseline(invalid, ['11110'], 2023, 'NOx')


def test_reported_zero_is_automatic_notice_but_does_not_assert_no_industrial_complexes():
    d, inputs = case(no_target=False)
    inputs = replace(inputs, capss=pd.concat([inputs.capss, pd.DataFrame([
        dict(sgg_code='11110', year=2023, sector=s, nox_tpy=0.) for s in POLICY_SECTORS['industrial_control']])]))
    c = evaluate_plan(d, inputs)
    assert all(r['delta_emission_tonnes'] == 0 for r in c['records'])
    assert any('산업 부문 배출량이 0' in s for s in c['conditions'])
    assert not any('사업장이 없어' in s or '산업단지' in s for s in c['conditions'])


def test_ab_mixed_vehicle_policy_and_reference_are_independent():
    d, inputs = case()
    d['b_enabled'] = True
    road = make_action('vehicle_restriction', 'temporary', ['11110'], d['start'], d['end'], 'NOx', 40.)
    d['plans']['B'] = [deepcopy(d['plans']['A'][0]), road]
    c = evaluate_plan(d, inputs)
    local = {r['plan']: r for r in c['records'] if r['region'] == '11110'}
    assert local['A']['reduction_tonnes'] == 0
    assert local['B']['reduction_tonnes'] == pytest.approx(1.4)
    d['reference_mode'] = 'planned'
    d['plans']['reference'] = deepcopy(d['plans']['A'])
    assert evaluate_plan(d, inputs)['records'] == c['records']


def test_no_target_has_no_activity_equipment_cost_and_manual_cost_is_retained():
    from clicomap.planning.activity_costs import default_profile, region_defaults, _package
    from clicomap.planning.economics import empty_economics, compare_costs
    d, _ = case('long_term')
    profile = default_profile()
    profile['regions']['11110'] = region_defaults(100000)
    flows, items, gaps = _package(d, d['plans']['A'], profile)
    assert not items and not gaps and all(all(v == 0 for v in r.values()) for r in flows.values())
    costs = empty_economics()
    costs['enabled'] = True
    costs['plans']['A'].update(investment=5., operating=0., savings=0., disruption=0.)
    d['decision_support'] = {'version': 1, 'economics': costs}
    assert compare_costs(d)[0]['present_cost'] == 5.


def test_multi_species_coefficients_cannot_reactivate_absent_target():
    from clicomap.planning.multi_species import defaults
    d, inputs = case()
    d['multi_species'] = defaults(d)
    for entry in d['multi_species']['profiles']['A'][0]['species'].values():
        entry.update(status='estimated', emission_share=1., control_efficiency=1., source='synthetic')
    c = evaluate_plan(d, inputs)
    assert all(r['reduction_tonnes'] == 0 for r in c['emission_analysis']['summary'])
    assert c['records'][0]['active_days'] == 0


def test_delayed_date_events_after_editor_reset_do_not_recreate_old_dates(monkeypatch):
    from clicomap.dashboard import schedule_picker
    state = {'other_plan_start': '2026-01-01'}
    monkeypatch.setattr(schedule_picker.st, 'session_state', state)
    schedule_picker._from_range('old_range', 'old_start', 'old_end')
    schedule_picker._from_pair('old_range', 'old_start', 'old_end')
    assert state == {'other_plan_start': '2026-01-01'}
    state.update(old_range=(), old_start='2026-01-01', old_end='2026-01-07')
    schedule_picker._from_range('old_range', 'old_start', 'old_end')
    assert state['old_start'] is None and state['old_end'] is None


@pytest.mark.parametrize('kind,policy', [('short_term', '사업장 일시 가동제한'), ('long_term', '사업장 저감시설 도입')])
def test_ui_save_edit_back_to_active(app, monkeypatch, kind, policy):
    from clicomap.dashboard import planning_data
    geo, stock, edges, weather = planning_data.load_inputs()
    monkeypatch.setattr(planning_data, 'load_inputs', lambda: (
        geo, stock.loc[stock.sector.eq('도로이동오염원')], edges, weather))
    app.radio(key='pw_mode').set_value(kind).run()
    app.radio(key=f'{kind}_rp_input_mode').set_value('policy_action_v1').run()
    app.selectbox(key=f'{kind}_rp_kind').set_value(policy).run()
    assert app.button(key=f'{kind}_rp_submit').disabled
    monkeypatch.setattr(planning_data, 'load_target_context', certified_absence_context)
    app.run()
    assert not any(c.label == '정책 대상 사업장 없음' for c in app.checkbox)
    assert not app.button(key=f'{kind}_rp_submit').disabled
    app.button(key=f'{kind}_rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    c = doc(app, kind)['calculation']
    assert no_industrial_target(c['input']['plans']['A'][0])
    assert all(r['reduction_tonnes'] == 0 for r in c['records'])
    assert any('자동 판별' in i.value for i in app.info)
    assert not app.exception and not app.error
    monkeypatch.setattr(planning_data, 'load_inputs', lambda: (geo, stock, edges, weather))
    monkeypatch.setattr(planning_data, 'load_target_context', lambda: None)
    app.button(key='edit_regional_policies_0').click().run()
    app.number_input(key=f'{kind}_rp_action_amount').set_value(20.).run()
    app.button(key=f'{kind}_rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    c = doc(app, kind)['calculation']
    assert c['input']['plans']['A'][0]['eligible_fraction'] == 1
    assert not no_industrial_target(c['input']['plans']['A'][0])
    assert next(r for r in c['records'] if r['region'] == c['input']['region'])['reduction_tonnes'] > 0
    assert not app.exception and not app.error
