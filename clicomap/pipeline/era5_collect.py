"""Resumable monthly CDS collection; --run downloads AND converts the requested range.

Default is a read-only plan, with no authentication or remote requests.
Credentials are loaded by cdsapi from its normal local configuration; never logged here.
"""
from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json
from pathlib import Path
import sys
import threading
from time import sleep

import numpy as np
import pandas as pd

from .common import fingerprint, write_json
from .era5_cds import (RAW, OUTPUT, convert, month_periods, month_path,
                       padding_path, read_archive)

DATASET = 'reanalysis-era5-single-levels'
API_VARIABLES = ['10m_u_component_of_wind', '10m_v_component_of_wind',
                 '2m_dewpoint_temperature', '2m_temperature', 'surface_pressure',
                 'total_precipitation', 'boundary_layer_height']
NETCDF_LOCK = threading.Lock()  # netCDF-C/HDF5 is not safe for simultaneous thread access.


def request_for(year, month, days, hours=range(24)):
    return {'product_type': ['reanalysis'], 'variable': API_VARIABLES.copy(),
            'year': [str(year)], 'month': [f'{month:02d}'],
            'day': [f'{day:02d}' for day in days], 'time': [f'{hour:02d}:00' for hour in hours],
            'area': [39, 124, 32, 132], 'data_format': 'netcdf', 'download_format': 'zip'}


def collection_jobs(start, end, raw=RAW):
    months = month_periods(start, end)
    before = months[0].start_time - pd.Timedelta(days=1)
    jobs = [{'path': padding_path(raw, months[0]),
             'request': request_for(before.year, before.month, [before.day], range(16, 24))}]
    for month in months:
        jobs.append({'path': month_path(raw, month),
                     'request': request_for(month.year, month.month, range(1, month.days_in_month+1))})
    return jobs


def verify_archive(path, request):
    with NETCDF_LOCK:
        hourly = read_archive(path)
    expected = pd.DatetimeIndex([f'{request["year"][0]}-{request["month"][0]}-{day} {hour}'
                                for day in request['day'] for hour in request['time']])
    if not hourly.times.equals(expected):
        raise ValueError(f'Timestamp coverage differs from request: {Path(path).name}')
    if not (np.array_equal(hourly.lat, np.arange(32, 39.001, .25))
            and np.array_equal(hourly.lon, np.arange(124, 132.001, .25))):
        raise ValueError(f'Grid differs from requested Korea bounding box: {Path(path).name}')
    return fingerprint(path)


def atomic_json(path, value):
    temporary = path.with_suffix(path.suffix + '.part')
    write_json(temporary, value)
    # Windows can briefly deny rename while another process inspects the file.
    # Retry only the same local atomic replace, never a remote CDS submission.
    for attempt in range(4):
        try:
            temporary.replace(path)
            return
        except PermissionError as exc:
            if getattr(exc, 'winerror', None) not in (5, 32, 33) or attempt == 3:
                raise
            sleep(.05 * 2**attempt)


def fetch_job(job, client):
    """Persist remote ID before download; restart resumes that ID instead of resubmitting.

    A failure/expired remote request requires inspection, not automatic re-submission.
    Existing files are checked, never overwritten with a new remote result.
    """
    path, request = job['path'], job['request']
    state_path = path.with_suffix('.collection.json')
    state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.is_file() else {}
    if state and (state.get('request') != request or state.get('dataset') != DATASET):
        raise ValueError(f'Saved request differs from current request: {path.name}')
    if path.is_file():
        result = verify_archive(path, request)
        if state.get('sha256') and state['sha256'] != result['sha256']:
            raise ValueError(f'Raw archive hash changed: {path.name}')
        state.update(dataset=DATASET, request=request, state='verified', **result)
        state.setdefault('retrieved_at', None)  # Do not infer retrieval time from file mtime.
        atomic_json(state_path, state)
        print(f'Reused verified archive: {path.name}', flush=True)
        return state
    if state.get('state') == 'submission_uncertain' and not state.get('request_id'):
        raise RuntimeError('Previous submission was interrupted before ID capture. Check CDS Your requests before retrying.')
    if state.get('request_id'):
        remote = client.client.get_remote(state['request_id'])
        print(f'Resuming {path.name}: {state["request_id"]}', flush=True)
    else:
        state = {'dataset': DATASET, 'request': request, 'state': 'submission_uncertain'}
        atomic_json(state_path, state)
        remote = client.retrieve(DATASET, request)
        state.update(request_id=remote.request_id, state='submitted',
                     submitted_at=pd.Timestamp.now(tz='UTC').isoformat())
        atomic_json(state_path, state)
        print(f'Submitted {path.name}: {state["request_id"]}', flush=True)
    temporary = path.with_suffix('.zip.part')
    # SDK retries network errors; its persistent job ID survives process restarts.
    remote.download(str(temporary))
    result = verify_archive(temporary, request)
    if path.exists():
        raise FileExistsError(f'Another process created {path.name}; both files retained')
    temporary.replace(path)
    state.update(state='verified', retrieved_at=pd.Timestamp.now(tz='UTC').isoformat(),
                 **{**result, 'source_file': fingerprint(path)['source_file']})
    atomic_json(state_path, state)
    print(f'Downloaded and verified: {path.name}', flush=True)
    return state


def make_client():
    import cdsapi
    # Explicitly disable token-bearing debug output and automatic server-side deletion.
    client = cdsapi.Client(url='https://cds.climate.copernicus.eu/api',
                           wait_until_complete=False, debug=False, quiet=True,
                           progress=False, delete=False, retry_max=5, sleep_max=30)
    if not hasattr(client, 'client'):
        raise RuntimeError('Use the current CDS API endpoint https://cds.climate.copernicus.eu/api')
    return client


def collect(start='2018-01', end='2025-12', raw=RAW, output=OUTPUT, workers=2):
    if workers not in (1, 2):
        raise ValueError('Use one or two concurrent requests')
    raw = Path(raw)
    raw.mkdir(parents=True, exist_ok=True)
    # Exclusive local lock prevents simultaneous collectors from submitting duplicates.
    lock = raw / 'collection.lock'
    with lock.open('x', encoding='utf-8') as stream:
        import os
        stream.write(str(os.getpid()))
    progress_path = raw / f'collection_{start}_{end}.json'
    progress = {'start': start, 'end': end, 'state': 'collecting', 'completed': []}
    try:
        jobs = collection_jobs(start, end, raw)
        clients = threading.local()
        def run_job(job):
            if not hasattr(clients, 'cds'):
                clients.cds = make_client()
            return fetch_job(job, clients.cds)
        # At most two outstanding jobs; after a failure no further job is submitted.
        iterator = iter(jobs)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            pending = {executor.submit(run_job, job): job for job in [next(iterator) for _ in range(min(workers, len(jobs)))]}
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                finished = [(pending.pop(future), future.result()) for future in done]
                for job, result in finished:
                    progress['completed'].append({'file': job['path'].name, 'sha256': result['sha256']})
                    atomic_json(progress_path, progress)
                    print(f'[{len(progress["completed"])}/{len(jobs)}] verified', flush=True)
                for _ in finished:
                    next_job = next(iterator, None)
                    if next_job is not None:
                        pending[executor.submit(run_job, next_job)] = next_job
        progress['state'] = 'converting'
        atomic_json(progress_path, progress)
        report = convert(start, end, raw, output)
        progress.update(state='complete', csv=report['output'], valid_rows=report['valid_rows'])
        atomic_json(progress_path, progress)
        return report
    except Exception as exc:
        # Never serialize request headers, access keys, signed download URLs or raw HTTP bodies.
        progress.update(state='stopped', error_type=type(exc).__name__)
        atomic_json(progress_path, progress)
        raise
    finally:
        lock.unlink()  # Only the exact lock exclusively created by this process.


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--start', default='2018-01')
    parser.add_argument('--end', default='2025-12')
    parser.add_argument('--raw', type=Path, default=RAW)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--run', action='store_true', help='Submit, download, verify, then convert all months')
    parser.add_argument('--workers', type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    if not args.run:
        jobs = collection_jobs(args.start, args.end, args.raw)
        print(json.dumps({'remote_requests_planned': len(jobs),
                          'monthly_archives': len(jobs)-1,
                          'existing_archives_not_yet_verified': sum(j['path'].is_file() for j in jobs),
                          'first_request': jobs[0]['request'], 'output_directory': str(args.output)},
                         ensure_ascii=False, indent=2))
        return
    try:
        collect(args.start, args.end, args.raw, args.output, args.workers)
    except Exception as exc:
        print(f'Collection stopped ({type(exc).__name__}). Check local CDS configuration, saved request state and CDS Your requests. No credentials printed.',
              file=sys.stderr, flush=True)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
