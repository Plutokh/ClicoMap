"""Finish this GFAS collection job with staged and final data audits.

This is a bounded local worker for an already-running collector, not a recurring
automation. It never restarts or duplicates remote requests and never trains.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd
import xarray as xr

from clicomap.pipeline import gfas_collect as collector, gfas_features as features, gfas_audit
from clicomap.pipeline.common import DATA, fingerprint

STATUS = gfas_audit.OUT / 'completion_status.json'


@contextmanager
def worker_lock():
    gfas_audit.OUT.mkdir(parents=True, exist_ok=True)
    with (gfas_audit.OUT / 'completion_worker.lock').open('a+b') as stream:
        if stream.tell() == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def global_month_check():
    global_path = DATA / 'raw/model_improvement_2026-09-12/gfas/gfas_v12_2025-03_global.nc'
    regional_path = collector.RAW / 'gfas_2025-03-01_2025-03-31.nc'
    pilot_quality = features.read_json(DATA / 'processed/gfas_v12/gfas_2025-03-01_2025-03-31_quality.json')
    if fingerprint(global_path)['sha256'] != pilot_quality['source']['sha256']:
        raise ValueError('Previously collected global reference changed')
    with xr.open_dataset(global_path) as original, xr.open_dataset(regional_path) as regional:
        crop = original.sel(latitude=slice(45, 25), longitude=slice(110, 135))
        for axis in ('latitude', 'longitude'):
            np.testing.assert_allclose(crop[axis].values, regional[axis].values, rtol=0, atol=1e-7)
        np.testing.assert_array_equal(crop.valid_time.values, regional.valid_time.values)
        if set(crop.data_vars) != set(regional.data_vars):
            raise ValueError('March reference variable sets differ')
        for variable in crop.data_vars:
            np.testing.assert_array_equal(crop[variable].values, regional[variable].values)
    result = {'month': '2025-03', 'days': 31, 'all_four_variables_exact': True,
              'global': fingerprint(global_path), 'regional': fingerprint(regional_path),
              'checked_at': pd.Timestamp.now(tz='UTC').isoformat()}
    collector.atomic_json(gfas_audit.OUT / 'global_march_comparison.json', result)
    return result


def run():
    started = time.monotonic()
    staged_count, last_printed = 0, None
    while time.monotonic() - started < 6 * 3600:
        progress = features.read_json(collector.OUT / 'collection_progress.json')
        completed = progress['completed_months']
        state = {'pid': os.getpid(), 'collector_pid': progress['pid'], 'phase': 'collecting',
                 'collected_months': completed, 'planned_months': 96,
                 'updated_at': pd.Timestamp.now(tz='UTC').isoformat(),
                 'model_updated': False, 'worker': fingerprint(__file__)}
        if progress['state'] == 'stopped':
            raise RuntimeError('Collector stopped; inspect saved request state before resuming')
        complete = progress['state'] == 'complete' and completed == 96
        if completed >= staged_count + 6 or complete:
            state['phase'] = 'feature_build'
            collector.atomic_json(STATUS, state)
            features.build(require_complete=complete)
            state['phase'] = 'audit'
            collector.atomic_json(STATUS, state)
            audit = gfas_audit.audit(require_complete=complete)
            staged_count = audit['audited_months']
            state['audited_months'] = staged_count
            if complete:
                state['phase'] = 'reference_checks'
                collector.atomic_json(STATUS, state)
                global_month_check()
                for script in ('check_gfas_features.py', 'check_gfas.py'):
                    subprocess.run([sys.executable, str(ROOT / 'scripts' / script)], cwd=ROOT, check=True)
                state.update(phase='complete', finished_at=pd.Timestamp.now(tz='UTC').isoformat(),
                             audit=fingerprint(gfas_audit.OUT / 'audit_status.json'),
                             global_comparison=fingerprint(gfas_audit.OUT / 'global_march_comparison.json'))
                collector.atomic_json(STATUS, state)
                print(json.dumps(state), flush=True)
                return
        state['phase'] = 'collecting'
        state['audited_months'] = staged_count
        collector.atomic_json(STATUS, state)
        if completed != last_printed:
            print(f'GFAS progress: collected {completed}/96, audited {staged_count}/96', flush=True)
            last_printed = completed
        time.sleep(15)
    raise TimeoutError('Collector did not finish within this bounded 6-hour validation run')


if __name__ == '__main__':
    with worker_lock():
        try:
            run()
        except Exception as exc:
            collector.atomic_json(STATUS, {'phase': 'failed', 'pid': os.getpid(),
                'error_type': type(exc).__name__, 'updated_at': pd.Timestamp.now(tz='UTC').isoformat(),
                'model_updated': False})
            raise
