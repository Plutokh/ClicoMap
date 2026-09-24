"""Real-engine export consistency and atomic refusal of invalid or stale inputs."""
import csv
from copy import deepcopy
from dataclasses import asdict, replace
import io
import json
from zipfile import ZipFile
import numpy as np
import pandas as pd
import pytest
from clicomap.data_access.paths import DataPaths
from clicomap.planning.contracts import PlanningInputs
from clicomap.planning import daily_export as exporter
from clicomap.planning.documents import fingerprint
from clicomap.planning.drafts import new_draft
from clicomap.planning.service import evaluate_plan
from clicomap.reporting.daily_download import daily_download
from clicomap.scenarios.regional import PolicyScenario
from clicomap.utils.file_revision import file_revision

@pytest.fixture
def export_case():
    codes = ('01110', '11140')
    capss = pd.DataFrame({'sgg_code': codes, 'sector': ['도로이동오염원'] * 2,
                          'year': [2023] * 2, 'nox_tpy': [3650., np.nan]})
    edges = pd.DataFrame({'source_sgg': codes, 'receptor_sgg': codes[::-1],
                          'distance_km': [10., 10.], 'bearing_deg': [90., 270.], 'adjacent': [False] * 2})
    inputs = PlanningInputs(codes, {'response_model': 'synthetic-only'}, capss, edges)
    draft = new_draft('emissions', codes[0], project_kind='short_term')
    draft.update(year=2025, end_year=2025, start='2025-01-01', end='2025-01-07', b_enabled=True)
    draft['plans']['A'] = [asdict(PolicyScenario('vehicle_restriction', (codes[0],),
        draft['start'], draft['end'], 50., eligible_fraction=.2, effect_mode='temporary',
        excluded_fraction=.1, compliance_fraction=.8, target_group='synthetic',
        active_dates=('2025-01-01', '2025-01-03', '2025-01-06')))]
    return draft, inputs

def read_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))

def test_real_three_day_mass_signs_flags_missing_and_b(export_case, tmp_path):
    draft, inputs = export_case
    calc = evaluate_plan(draft, inputs)
    before = deepcopy(calc)
    target = tmp_path / 'daily.csv'
    result = exporter.export_daily_csv(calc, inputs, target, {'01110': '대상 지역'})
    rows = read_rows(target)
    assert target.read_bytes().startswith(b'\xef\xbb\xbf')
    assert result['row_count'] == len(rows) == 28
    assert len({(r['region'], r['date'], r['plan']) for r in rows}) == len(rows)
    local = [r for r in rows if r['region'] == '01110' and r['plan'] == 'A']
    assert sum(float(r['reduction_tonnes']) for r in local) == pytest.approx(2.16)
    assert sum(float(r['delta_emission_tonnes']) for r in local) == pytest.approx(-2.16)
    assert sum(int(r['active_days']) for r in local) == 3
    assert sum(int(r['scheduled_days']) for r in local) == 3
    assert all(r['reference_emission_tonnes'] == '' for r in rows if r['region'] == '11140')
    assert all(float(r['delta_emission_tonnes']) == 0 for r in rows if r['plan'] == 'B')
    assert all(json.loads(r['data_versions']) == calc['versions'] for r in rows)
    assert calc == before

def test_identical_reference_and_plans_are_zero(export_case, tmp_path):
    draft, inputs = export_case
    draft['reference_mode'] = 'planned'
    draft['plans']['reference'] = deepcopy(draft['plans']['A'])
    draft['plans']['B'] = deepcopy(draft['plans']['A'])
    target = tmp_path / 'identical.csv'
    exporter.export_daily_csv(evaluate_plan(draft, inputs), inputs, target, {})
    assert all(float(r['delta_emission_tonnes']) == 0 for r in read_rows(target))

@pytest.mark.parametrize('start,end,days', [(2024, 2024, 366), (2025, 2025, 365), (2024, 2028, 1827)])
def test_calendar_year_and_maximum_duration(export_case, tmp_path, start, end, days):
    _, inputs = export_case
    draft = new_draft('emissions', inputs.codes[0], project_kind='long_term')
    draft.update(year=start, end_year=end, b_enabled=True)
    draft['plans']['A'] = [asdict(PolicyScenario('ev_transition', (inputs.codes[0],),
        f'{start}-01-01', f'{start}-12-31', 20.))]
    calc = evaluate_plan(draft, inputs)
    target = tmp_path / 'annual.csv'
    result = exporter.export_daily_csv(calc, inputs, target, {})
    rows = read_rows(target)
    assert len(rows) == result['row_count'] == days * 4
    for summary in calc['records']:
        part = [r for r in rows if (r['plan'], r['region']) == (summary['plan'], summary['region'])]
        assert sum(float(r['reduction_tonnes']) for r in part) == pytest.approx(summary['reduction_tonnes'])

@pytest.mark.parametrize('field', ['reference_emission_tonnes', 'delta_emission_tonnes', 'reduction_tonnes',
    'reference_emission_tpy', 'delta_emission_tpy', 'neighbor_emission_exposure_tpy', 'evaluated_days',
    'active_days', 'scheduled_days', 'weather_fallback_fraction', 'targeted'])
def test_summary_mismatch_never_publishes_partial_file(export_case, tmp_path, field):
    draft, inputs = export_case
    calc = evaluate_plan(draft, inputs)
    row = calc['records'][0]
    row[field] = not row[field] if field == 'targeted' else row[field] + 1
    target = tmp_path / 'daily.csv'
    target.write_bytes(b'existing output')
    with pytest.raises(ValueError, match='summary mismatch'):
        exporter.export_daily_csv(calc, inputs, target, {})
    assert target.read_bytes() == b'existing output'
    assert list(tmp_path.iterdir()) == [target]

@pytest.mark.parametrize('fault', ['hash', 'versions', 'invalid_period'])
def test_stale_or_invalid_request_refused_before_output(export_case, tmp_path, monkeypatch, fault):
    draft, inputs = export_case
    calc = evaluate_plan(draft, inputs)
    if fault == 'hash':
        calc['input_hash'] = 'tampered'
    elif fault == 'versions':
        calc['versions'] = {'response_model': 'old'}
    else:
        calc['input']['end'] = '2025-03-01'
        calc['input_hash'] = fingerprint(calc['input'])
    monkeypatch.setattr(exporter, 'simulate_project', lambda *a, **k: pytest.fail('must not recalculate'))
    with pytest.raises(ValueError):
        exporter.export_daily_csv(calc, inputs, tmp_path / 'daily.csv', {})
    assert not list(tmp_path.iterdir())

@pytest.mark.parametrize('fault', ['duplicate', 'missing', 'region', 'date', 'year_repeat', 'year_missing'])
def test_daily_grid_cannot_hide_missing_or_duplicate_rows(export_case, tmp_path, monkeypatch, fault):
    draft, inputs = export_case
    calc = evaluate_plan(draft, inputs)
    original = exporter.simulate_project
    def damaged(*args, **kwargs):
        for chunk in original(*args, **kwargs):
            if fault == 'year_missing':
                continue
            if fault == 'duplicate':
                chunk = pd.concat([chunk, chunk.iloc[:1]], ignore_index=True)
            elif fault == 'missing':
                chunk = chunk.iloc[1:]
            elif fault == 'region':
                chunk.loc[0, 'sgg_code'] = '99999'
            elif fault == 'date':
                chunk.loc[0, 'date'] = pd.Timestamp('2025-02-01')
            yield chunk
            if fault == 'year_repeat':
                yield chunk
    monkeypatch.setattr(exporter, 'simulate_project', damaged)
    with pytest.raises(ValueError):
        exporter.export_daily_csv(calc, inputs, tmp_path / 'daily.csv', {})
    assert not list(tmp_path.iterdir())

@pytest.mark.parametrize('phase', ['before', 'during'])
@pytest.mark.parametrize('change', ['write', 'delete', 'create'])
def test_input_revision_changes_are_refused(export_case, tmp_path, phase, change):
    draft, inputs = export_case
    source = tmp_path / 'source.parquet'
    if change != 'create':
        source.write_bytes(b'original')
    inputs = replace(inputs, cache_key=(file_revision(source),))
    calc = evaluate_plan(draft, inputs)
    def alter(*args):
        if change == 'delete':
            source.unlink(missing_ok=True)
        else:
            source.write_bytes(b'different data')
    if phase == 'before':
        alter()
    target = tmp_path / 'output.csv'
    with pytest.raises(ValueError, match='revisions changed'):
        exporter.export_daily_csv(calc, inputs, target, {}, alter if phase == 'during' else None)
    assert not target.exists()
    assert not list(tmp_path.glob('.*.tmp'))

def test_input_destination_cannot_be_overwritten(export_case, tmp_path):
    draft, inputs = export_case
    source = tmp_path / 'source.csv'
    source.write_bytes(b'input')
    inputs = replace(inputs, cache_key=(file_revision(source),))
    with pytest.raises(ValueError, match='overwrite'):
        exporter.export_daily_csv(evaluate_plan(draft, inputs), inputs, source, {})
    assert source.read_bytes() == b'input'

def test_zip_has_exact_metadata_and_cleans_job(export_case, tmp_path):
    draft, inputs = export_case
    calc = evaluate_plan(draft, inputs)
    paths = DataPaths(tmp_path / 'data', tmp_path / 'output')
    result = daily_download(calc, inputs, {}, paths)
    with ZipFile(io.BytesIO(result['data'])) as archive:
        assert set(archive.namelist()) == {'clicomap-daily.csv', 'calculation.json'}
        meta = json.loads(archive.read('calculation.json'))
        rows = list(csv.DictReader(io.StringIO(archive.read('clicomap-daily.csv').decode('utf-8-sig'))))
    assert len(rows) == result['row_count'] == meta['row_count'] == 28
    assert meta['input'] == json.loads(json.dumps(calc['input']))
    assert meta['input_hash'] == calc['input_hash']
    assert list(paths.output_path('daily-downloads').iterdir()) == []
