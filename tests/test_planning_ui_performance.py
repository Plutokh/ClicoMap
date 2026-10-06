"""Reuse expensive work while retaining validation, fresh metadata and UI state."""
from copy import deepcopy
from dataclasses import replace

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point

from clicomap.dashboard import planning_calculation as calculation, policy_map
from clicomap.planning import documents
from clicomap.planning.contracts import ComparisonResult, PlanningInputs
from clicomap.planning.drafts import new_draft
from clicomap.planning.economics import empty_economics
from clicomap.planning.decision_evidence import capture_evidence


def test_metadata_edits_reuse_physical_comparison_but_refresh_signed_snapshot(monkeypatch):
    calculation.clear_calculation_cache()
    calls = []

    def compute(request, inputs, progress):
        calls.append(deepcopy(request))
        return ComparisonResult([{'region': request['region'], 'amount': request['activity']}], [])

    monkeypatch.setattr(calculation.service, 'compute_plan', compute)
    request = new_draft('emissions', '11110', project_kind='short_term')
    inputs = PlanningInputs(('11110', '11140'), {'response_model': 'test'},
                            pd.DataFrame({'a': [1]}), pd.DataFrame({'a': [1]}),
                            cache_key=(('unique-ui-performance-input', 1, 1),))
    before = calculation.evaluate_plan(request, inputs)
    edited = deepcopy(request)
    edited.update(name='Renamed plan', input_note='A revised assumption note', example=True,
                  decision_support={'version': 1, 'economics': empty_economics()})
    assert documents.is_stale(before, edited, inputs.versions)
    after = calculation.evaluate_plan(edited, inputs)
    assert len(calls) == 1 and before['records'] == after['records']
    assert after['input'] == edited and after['input_hash'] != before['input_hash']
    assert not documents.is_stale(after, edited, inputs.versions)
    after['records'][0]['amount'] = -99
    assert calculation.evaluate_plan(edited, inputs)['records'][0]['amount'] == 0
    invalid = dict(edited, name='')
    with pytest.raises(ValueError):
        calculation.evaluate_plan(invalid, inputs)
    assert len(calls) == 1
    changed = dict(edited, activity=2.)
    assert calculation.evaluate_plan(changed, inputs)['records'][0]['amount'] == 2.
    calculation.evaluate_plan(dict(changed, region='11140'), inputs)
    calculation.evaluate_plan(changed, replace(inputs, cache_key=(('unique-ui-performance-input', 1, 2),)))
    assert len(calls) == 4
    calculation.clear_calculation_cache()


def test_fresh_evidence_on_cache_hit_keeps_physical_inputs_and_results(monkeypatch):
    from datetime import datetime, timedelta, timezone
    calculation.clear_calculation_cache()
    calls = []
    def compute(request, inputs, progress):
        calls.append(True)
        return ComparisonResult([{'region': request['region'], 'amount': 1}], [])
    monkeypatch.setattr(calculation.service, 'compute_plan', compute)
    request = new_draft('emissions', '11110', project_kind='short_term')
    inputs = PlanningInputs(('11110',), {'response_model': 'test'},
                            pd.DataFrame({'a': [1]}), pd.DataFrame({'a': [1]}),
                            cache_key=(('evidence-cache-hit', 1, 1),))
    now = datetime.now(timezone.utc)
    first_evidence = capture_evidence(request, now=now)
    second_evidence = capture_evidence(request, now=now + timedelta(seconds=1))
    first = calculation.evaluate_plan(request, inputs, decision_evidence=first_evidence)
    second = calculation.evaluate_plan(request, inputs, decision_evidence=second_evidence)
    assert len(calls) == 1
    assert first['records'] == second['records'] and first['input_hash'] == second['input_hash']
    assert first['decision_evidence_hash'] != second['decision_evidence_hash']
    assert first['decision_evidence'] == first_evidence
    assert second['decision_evidence'] == second_evidence
    calculation.clear_calculation_cache()


def test_map_cache_tracks_coordinates_order_codes_and_crs_without_aliasing():
    policy_map._geometry_cached.clear()
    geo = gpd.GeoDataFrame({'sgg_code': ['11110', '11140']},
                           geometry=[Point(127, 37), Point(128, 36)], crs='EPSG:4326')
    first = policy_map._geometry(geo)
    first['features'][0]['properties']['sgg_code'] = 'mutated'
    assert policy_map._geometry(geo)['features'][0]['properties']['sgg_code'] == '11110'
    moved = geo.copy()
    moved.loc[0, 'geometry'] = Point(126, 35)
    assert policy_map._geometry(moved)['features'][0]['geometry']['coordinates'] == [126., 35.]
    assert policy_map._geometry(geo.iloc[::-1])['features'][0]['properties']['sgg_code'] == '11140'
    renamed = geo.assign(sgg_code=['11111', '11140'])
    assert policy_map._geometry(renamed)['features'][0]['properties']['sgg_code'] == '11111'
    assert policy_map._geometry(geo.to_crs(5179)) != policy_map._geometry(geo)
    policy_map._geometry_cached.clear()


def test_closed_details_skip_map_and_open_close_preserves_calculation(app, monkeypatch):
    from clicomap.dashboard import planning_results

    calls = []
    original = planning_results._regional_details

    def counted(*args):
        calls.append(True)
        return original(*args)

    monkeypatch.setattr(planning_results, '_regional_details', counted)
    app.button(key='pw_copy_b').click().run()
    app.button(key='pw_calculate').click().run()
    saved = deepcopy(app.session_state['planning_documents']['research']['calculation'])
    assert not app.exception and not calls
    app.session_state['pw_result_details'] = True
    app.run()
    assert not app.exception and len(calls) == 1
    app.radio(key='pw_detail_plan').set_value('B').run()
    app.session_state['pw_result_details'] = False
    app.run()
    closed_calls = len(calls)
    app.run()
    assert not app.exception and len(calls) == closed_calls
    app.session_state['pw_result_details'] = True
    app.run()
    assert app.radio(key='pw_detail_plan').value == 'B'
    assert app.session_state['planning_documents']['research']['calculation'] == saved


def test_file_backed_ui_recalculation_does_not_replay_old_progress_placeholder(app, monkeypatch):
    from clicomap.dashboard import planning_data

    monkeypatch.setattr(planning_data, 'input_revision', lambda: (('ui-cache-replay', 1, 1),))
    calls = []
    original = calculation.service.compute_plan

    def counted(*args):
        calls.append(True)
        return original(*args)

    monkeypatch.setattr(calculation.service, 'compute_plan', counted)
    app.radio(key='pw_mode').set_value('long_term').run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    before = deepcopy(app.session_state['planning_documents']['long_term']['calculation'])
    app.text_input(key='pw_name').set_value('Renamed cached investment').run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception and len(calls) == 1
    after = app.session_state['planning_documents']['long_term']['calculation']
    assert after['records'] == before['records']
    assert after['input']['name'] == 'Renamed cached investment'
    assert after['input_hash'] != before['input_hash']
