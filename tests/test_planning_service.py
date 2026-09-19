"""Compare the new service with outputs captured before extraction at 52ed9a2."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys

import pandas as pd
import pytest

from clicomap.planning import documents
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.service import evaluate_plan
from clicomap.planning.state import copy_alternative, replace_document, update_draft
from clicomap.planning.drafts import document_mode
from clicomap.reporting.project_report import report_html
from clicomap.reporting.project_export import regional_results_csv, project_series_csv
from clicomap.scenarios.response_curve import RegionalResponseCurve

BASELINE = json.loads((Path(__file__).parent / 'fixtures/planning_before_refactor.json').read_text(encoding='utf-8'))


def inputs_for(case):
    return PlanningInputs(tuple(BASELINE['codes']), deepcopy(case['snapshot']['versions']),
        pd.DataFrame(BASELINE['capss']), pd.DataFrame(BASELINE['edges']),
        curve=RegionalResponseCurve(deepcopy(BASELINE['curve'])))


@pytest.mark.parametrize('case', BASELINE['cases'], ids=lambda case: case['kind'])
def test_original_calculations_files_html_and_csv_remain_identical(case, monkeypatch):
    request = deepcopy(case['draft'])
    inputs = inputs_for(case)
    capss, edges = inputs.capss.copy(deep=True), inputs.edges.copy(deep=True)
    monkeypatch.setattr(documents, 'now', lambda: case['snapshot']['calculated_at'])
    actual = evaluate_plan(request, inputs)
    assert actual == case['snapshot']
    assert request == case['draft']
    pd.testing.assert_frame_equal(inputs.capss, capss)
    pd.testing.assert_frame_equal(inputs.edges, edges)
    document = documents.make_document(request, actual, case['document']['created_at'])
    assert document == case['document']
    assert documents.parse_document(documents.dumps(document), inputs.codes, inputs.curve.bundle['receptor_ids']) == (document, False)
    assert report_html(actual, BASELINE['names']) == case['html']
    assert regional_results_csv(actual, BASELINE['names']).decode('utf-8-sig') == case['csv']
    # Returned snapshots do not alias a caller's request, versions, or subsequent run.
    actual['input']['plans']['A'].append({'sentinel': True})
    actual['versions']['response_model'] = 'changed'
    assert evaluate_plan(request, inputs) == case['snapshot']


def test_v4_saved_input_hash_and_absent_fields_are_preserved():
    saved = BASELINE['v4']
    actual, legacy = documents.parse_document(documents.dumps(saved), BASELINE['codes'], BASELINE['curve']['receptor_ids'])
    assert not legacy and actual == saved
    assert 'project_kind' not in actual['calculation']['input']
    assert documents.fingerprint(actual['calculation']['input']) == saved['calculation']['input_hash']


def test_service_rejects_invalid_input_before_computing():
    case = BASELINE['cases'][1]
    request = deepcopy(case['draft'])
    request['region'] = 'unsupported'
    def forbidden(*args):
        pytest.fail('Invalid requests must not invoke the engine')
    with pytest.raises(ValueError):
        evaluate_plan(request, inputs_for(case), compute=forbidden)
    with pytest.raises(ValueError, match='자료·모델 버전'):
        evaluate_plan(case['draft'], replace(inputs_for(case), versions={}), compute=forbidden)
    with pytest.raises(ValueError, match='지역 배출자료'):
        evaluate_plan(case['draft'], replace(inputs_for(case), capss=None), compute=forbidden)


@pytest.mark.parametrize('case', BASELINE['cases'], ids=lambda case: case['kind'])
def test_copy_and_edit_transitions_preserve_other_plans_and_old_snapshot(case):
    original = deepcopy(case['draft'])
    copied = copy_alternative(original, 'A', 'B')
    key = 'reductions' if original['workflow'] == 'research' else 'plans'
    assert copied[key]['B'] == original[key]['A']
    assert copied['b_enabled'] and original == case['draft']
    copied['plans']['A'].append({'sentinel': True})
    assert {'sentinel': True} not in copied['plans']['B']
    assert original == case['draft']
    original['reference_mode'] = 'none'
    copied = copy_alternative(original, 'reference', 'A')
    assert copied[key]['A'] == (0. if key == 'reductions' else [])
    changed = update_draft(case['document'], copied)
    assert changed['calculation'] == case['snapshot']
    assert documents.is_stale(changed['calculation'], changed['draft'], changed['calculation']['versions'])


def test_import_replaces_only_the_selected_document_and_does_not_alias():
    original = {document_mode(c['draft']): deepcopy(c['document']) for c in BASELINE['cases']}
    replacement = deepcopy(BASELINE['cases'][0]['document'])
    replacement['draft']['name'] = 'imported'
    result = replace_document(original, replacement)
    assert result['research'] == replacement
    assert all(result[key] == original[key] for key in original if key != 'research')
    result['research']['draft']['name'] = 'edited'
    assert replacement['draft']['name'] == 'imported'
    assert original['research'] == BASELINE['cases'][0]['document']


@pytest.mark.parametrize('case', BASELINE['cases'][2:], ids=lambda case: case['kind'])
def test_project_csv_retains_selected_region_and_cumulative_missing_values(case):
    snapshot = deepcopy(case['snapshot'])
    local = pd.DataFrame(snapshot['series'])
    local = local[local.region.eq(snapshot['input']['region'])].copy()
    if case['kind'] == 'long_term':
        local['cumulative_reduction_tonnes'] = local.groupby('plan').reduction_tonnes.transform(lambda v: v.cumsum(skipna=False))
    assert project_series_csv(snapshot) == local.to_csv(index=False).encode('utf-8-sig')
    assert snapshot == case['snapshot']


def test_service_reporting_and_data_access_import_without_streamlit():
    code = '''
import sys
from clicomap.planning.service import evaluate_plan
from clicomap.planning.state import copy_alternative
from clicomap.reporting.project_report import report_html
from clicomap.data_access.planning_inputs import load_planning_inputs
assert 'streamlit' not in sys.modules
assert not any(name.startswith('clicomap.dashboard') for name in sys.modules)
'''
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
