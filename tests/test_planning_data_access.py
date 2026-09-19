"""Explicit input roots, read-only loading, and isolated cache identities."""
from dataclasses import replace
import os
from pathlib import Path

import pandas as pd
import pytest

from clicomap.data_access.paths import DataPaths
from clicomap.data_access import planning_inputs as source
from clicomap.dashboard import planning_data as ui_data, planning_calculation as ui_calculation
from clicomap.planning.contracts import ComparisonResult, PlanningInputs
from clicomap.planning.drafts import new_draft
from clicomap.planning import documents


def test_output_root_is_separate_and_output_paths_cannot_escape(tmp_path):
    paths = DataPaths(tmp_path / 'inputs', tmp_path / 'outputs')
    assert paths.output_path('job-a/report.html') == tmp_path / 'outputs/job-a/report.html'
    assert not paths.output_root.exists()  # Resolving does not create files.
    for name in ('../escaped.csv', '.', paths.data_root / 'raw.csv'):
        with pytest.raises(ValueError):
            paths.output_path(name)
    with pytest.raises(ValueError):
        DataPaths(paths.data_root, paths.data_root / 'results')


def test_identical_file_metadata_in_two_roots_does_not_alias_ui_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(source, 'read_geography', lambda path: pd.DataFrame({'sgg_code': ['11110']}))
    ui_data._load_inputs.clear()
    ui_data._load_geography.clear()
    sizes = []
    for folder, amount in [('a', 100.), ('b', 200.)]:
        root = tmp_path / folder
        path = root / 'processed/capss_sector_yearly.parquet'
        path.parent.mkdir(parents=True)
        pd.DataFrame({'nox_tpy': [amount]}).to_parquet(path)
        os.utime(path, ns=(1_700_000_000_000_000_000,) * 2)
        sizes.append(path.stat().st_size)
        monkeypatch.setenv('CLICOMAP_DATA_ROOT', str(root))
        assert ui_data.load_inputs()[1].nox_tpy.iloc[0] == amount
    assert sizes[0] == sizes[1]
    ui_data._load_inputs.clear()
    ui_data._load_geography.clear()


def test_headless_loader_detects_files_changed_during_load(tmp_path, monkeypatch):
    paths = DataPaths(tmp_path / 'inputs', tmp_path / 'outputs')
    monkeypatch.setattr(source, 'read_geography', lambda path: pd.DataFrame({'sgg_code': ['11110']}))
    def changed(revisions):
        paths.processed.mkdir(parents=True)
        (paths.processed / 'capss_sector_yearly.parquet').write_bytes(b'replaced')
        return None, None, None
    monkeypatch.setattr(source, 'read_tables', changed)
    with pytest.raises(ValueError, match='파일이 변경'):
        source.load_planning_inputs(paths)
    assert not paths.output_root.exists()


def test_ui_cache_uses_paths_and_revisions_but_takes_fresh_isolated_snapshots(monkeypatch):
    ui_calculation.clear_calculation_cache()
    request = new_draft('emissions', '11110')
    calls = []
    def compute(request, inputs, progress):
        calls.append(inputs.cache_key)
        return ComparisonResult([{'region': '11110', 'amount': float(inputs.capss.amount.iloc[0])}], [])
    monkeypatch.setattr(ui_calculation.service, 'compute_plan', compute)
    times = iter(['2026-09-19T00:00:00+00:00', '2026-09-19T00:00:01+00:00', '2026-09-19T00:00:02+00:00', '2026-09-19T00:00:03+00:00'])
    monkeypatch.setattr(documents, 'now', lambda: next(times))
    inputs = PlanningInputs(('11110',), {'response_model': 'test'}, pd.DataFrame({'amount': [100.]}),
                            pd.DataFrame({'edge': [1]}), cache_key=(('a/input', 10, 1),))
    first = ui_calculation.evaluate_plan(request, inputs)
    first['records'][0]['amount'] = -1
    second = ui_calculation.evaluate_plan(request, inputs)
    assert second['records'][0]['amount'] == 100.
    assert first['calculated_at'] != second['calculated_at'] and len(calls) == 1
    other = replace(inputs, capss=pd.DataFrame({'amount': [200.]}), cache_key=(('b/input', 10, 1),))
    assert ui_calculation.evaluate_plan(request, other)['records'][0]['amount'] == 200.
    revised = replace(inputs, capss=pd.DataFrame({'amount': [300.]}), cache_key=(('a/input', 10, 2),))
    assert ui_calculation.evaluate_plan(request, revised)['records'][0]['amount'] == 300.
    assert len(calls) == 3
    ui_calculation.clear_calculation_cache()
