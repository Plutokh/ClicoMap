"""Standalone entry points and stored classes use one canonical package identity."""
import ast
from pathlib import Path
import subprocess
import sys

import joblib

from clicomap.pipeline.model import ForecastBaseline
from clicomap.pipeline.nonnegative_boosting import NonnegativeSquaredBoosting
from clicomap.scenarios.regional import PolicyScenario

ROOT = Path(__file__).resolve().parents[1]


def test_planning_boundaries_do_not_depend_on_ui_or_reporting():
    for package in ('planning', 'reporting', 'data_access'):
        for path in (ROOT / 'clicomap' / package).glob('*.py'):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                modules = ([node.module] if isinstance(node, ast.ImportFrom) and node.module
                           else [item.name for item in node.names] if isinstance(node, ast.Import) else [])
                for module in modules:
                    assert not module.startswith(('streamlit', 'clicomap.dashboard')), path
                    if package == 'planning':
                        assert not module.startswith(('clicomap.reporting', 'clicomap.data_access')), path


def test_no_legacy_top_level_imports_in_application():
    legacy = {'dashboard', 'pipeline', 'scenarios', 'mock', 'utils'}
    for path in (ROOT / 'clicomap').rglob('*.py'):
        if 'data' in path.relative_to(ROOT / 'clicomap').parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                assert node.module.split('.')[0] not in legacy, path
            elif isinstance(node, ast.Import):
                assert not legacy.intersection(a.name.split('.')[0] for a in node.names), path


def test_standalone_bootstrap_and_joblib_classes_from_another_working_directory(tmp_path):
    artifact = tmp_path / 'classes.joblib'
    joblib.dump([ForecastBaseline(), NonnegativeSquaredBoosting(),
                 PolicyScenario('ev_transition', ('11110',), '2024-01-01', '2024-12-31', 20.)], artifact)
    code = '''
import runpy, sys
runpy.run_path(sys.argv[1], run_name='bootstrap_test')
import joblib
from clicomap.dashboard import planning_workspace, planning_results
from clicomap.pipeline.model import ForecastBaseline
from clicomap.pipeline.nonnegative_boosting import NonnegativeSquaredBoosting
from clicomap.scenarios.regional import PolicyScenario
items = joblib.load(sys.argv[2])
assert [type(x) for x in items] == [ForecastBaseline, NonnegativeSquaredBoosting, PolicyScenario]
legacy = ('dashboard', 'pipeline', 'scenarios', 'mock', 'utils')
assert not any(name == p or name.startswith(p + '.') for name in sys.modules for p in legacy)
'''
    completed = subprocess.run([sys.executable, '-c', code, str(ROOT / 'clicomap/app.py'), str(artifact)],
                               cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stderr
