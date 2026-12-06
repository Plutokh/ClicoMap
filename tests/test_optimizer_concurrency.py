"""Concurrent callers must preserve exact results and contain native failures.

Actual HiGHS stress runs in a subprocess: a Windows access violation must never
be hidden by a zero process exit or bring down the pytest coordinator itself.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier, Lock
import time
from types import SimpleNamespace

import numpy as np
import pytest

from clicomap.planning import portfolio_optimizer as optimizer


def test_concurrent_sessions_never_overlap_native_milp_entry(monkeypatch):
    state = dict(active=0, peak=0, calls=0)
    guard = Lock()
    start = Barrier(8)

    def native(**kwargs):
        assert kwargs['options'].get('threads') == (1 if sys.platform == 'win32' else None)
        with guard:
            state['active'] += 1
            state['peak'] = max(state['peak'], state['active'])
            state['calls'] += 1
        try:
            # Release the GIL as the installed native HiGHS run() binding does.
            time.sleep(.01)
            return SimpleNamespace(status=0, x=np.array([1., 1., 1.]))
        finally:
            with guard:
                state['active'] -= 1

    monkeypatch.setattr(optimizer, 'milp', native)
    actions = [dict(id='one', capacity=1, public_cost_krw=7,
                    effects_kg={'declared': {'NOx': 1.}})]

    def session(_):
        start.wait(timeout=5)
        return optimizer.solve(deepcopy(actions), ['declared'], budget_krw=7, primary='NOx')

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(session, range(8)))
    assert state == dict(active=0, peak=1, calls=24)
    assert all(result == results[0] for result in results)
    assert results[0]['quantities'] == [1]
    assert results[0]['public_cost_krw'] == 7
    assert results[0]['worst_primary_kg'] == 1.
    assert optimizer.VERSION == 'integer_policy_portfolio_v1'


def _native_probe():
    """Bounded real public inputs, including short-lived caller-thread teardown."""
    from clicomap.data_access.policy_portfolio import load_portfolio
    from clicomap.planning.portfolio_units import build
    from portfolio_support import request

    units = build(load_portfolio()['catalog'], request())
    actions = units['actions']
    scenarios = [case['id'] for case in units['scenarios']]
    jobs = [(budget, primary) for budget in (0, 1_000_000, 50_000_000, 100_000_000)
            for primary in ('NOx', 'PM2.5')]

    def run(job):
        budget, primary = job
        return optimizer.solve(actions, scenarios, budget_krw=budget, primary=primary)

    expected = {job: run(job) for job in jobs}
    assert expected[(50_000_000, 'NOx')]['quantities'] == [3, 4]
    assert expected[(100_000_000, 'NOx')]['quantities'] == [3, 60]
    assert expected[(1_000_000, 'NOx')]['quantities'] == [0, 1]
    assert expected[(1_000_000, 'PM2.5')]['quantities'] == [0, 0]
    for _ in range(2):
        start = Barrier(3)

        def caller(index):
            if index < 3:
                start.wait(timeout=5)
            job = jobs[index % len(jobs)]
            result = run(job)
            assert result == expected[job], (job, result, expected[job])
            return result['public_cost_krw']

        with ThreadPoolExecutor(max_workers=3) as pool:
            outputs = list(pool.map(caller, range(16)))
        assert len(outputs) == 16
    print(json.dumps(dict(ok=True, calls=40, optimizer=optimizer.VERSION,
                          omp=os.environ.get('OMP_NUM_THREADS')), sort_keys=True))


@pytest.mark.parametrize('omp', [None, '1'], ids=['native-default', 'omp-one'])
def test_real_concurrent_public_plans_have_no_native_fault_or_result_drift(omp):
    path = Path(__file__).resolve()
    root = path.parents[1]
    code = ('import runpy,sys; '
            f'sys.path.insert(0,{str(path.parent)!r}); '
            f"runpy.run_path({str(path)!r})['_native_probe']()")
    env = os.environ.copy()
    env['PYTHONUTF8'] = '1'
    if omp is None:
        env.pop('OMP_NUM_THREADS', None)
    else:
        env['OMP_NUM_THREADS'] = omp
    process = subprocess.run([sys.executable, '-X', 'faulthandler', '-c', code],
                             cwd=root, env=env, capture_output=True, text=True,
                             encoding='utf-8', errors='replace', timeout=45)
    output = process.stdout + process.stderr
    assert process.returncode == 0, output
    assert 'Windows fatal exception' not in output, output
    assert 'access violation' not in output.lower(), output
    assert 'Fatal Python error' not in output, output
    assert '"ok": true' in process.stdout, output
