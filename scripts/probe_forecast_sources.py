"""Small, resumable official CAMS forecast pilot; no target observations read.

Only the user's existing official ADS configuration is used. No licence is
accepted by this script. Public catalogue responses and precise requests are
preserved. Errors are reduced to status/type so SDK credentials never get logged.
"""
import argparse
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import requests
import xarray as xr

from clicomap.pipeline.common import DATA, fingerprint, write_json
from clicomap.pipeline.gfas_collect import make_client, atomic_json

OUT = DATA / 'raw/forecast_readiness_v1'
DATASET = 'cams-global-atmospheric-composition-forecasts'
CATALOGUE = 'https://ads.atmosphere.copernicus.eu/api/catalogue/v1/collections/' + DATASET


def catalogue():
    response = requests.get(CATALOGUE, timeout=30)
    response.raise_for_status()
    catalog = response.json()
    link = next(x['href'] for x in catalog['links'] if x['rel'] == 'form')
    response = requests.get(link, timeout=30)
    response.raise_for_status()
    form = response.json()
    write_json(OUT / 'catalogue.json', catalog)
    write_json(OUT / 'form.json', form)
    write_json(OUT / 'catalogue_provenance.json', {'retrieved_at': pd.Timestamp.now(tz='UTC').isoformat(),
        'catalogue_url': CATALOGUE, 'form_url': link, 'catalogue': fingerprint(OUT / 'catalogue.json'),
        'form': fingerprint(OUT / 'form.json')})
    # Discover the exact public form spelling (including the micro symbol).
    variable = next(e for e in form if e.get('name') == 'variable')
    candidates = []
    def walk(value):
        if isinstance(value, dict):
            for k, v in value.items():
                if k == 'particulate_matter_2.5um':
                    candidates.append(k)
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str) and value == 'particulate_matter_2.5um':
            candidates.append(value)
    walk(variable)
    names = sorted(set(candidates))
    if len(names) != 1:
        raise ValueError('Could not unambiguously resolve the PM2.5 variable')
    return names[0]


def verify_archive(path):
    summaries = []
    # Never extract arbitrary archive paths; xarray reads each member from memory.
    import numpy as np
    import tempfile
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.endswith('.nc'):
                continue
            with tempfile.TemporaryDirectory() as folder:
                member = Path(folder) / 'forecast.nc'
                member.write_bytes(archive.read(name))
                ds = xr.open_dataset(member, engine='netcdf4')
                summaries.append({'member': name, 'sizes': dict(ds.sizes),
                    'variables': {v: {'units': ds[v].attrs.get('units'),
                        'minimum': float(ds[v].min()), 'maximum': float(ds[v].max()),
                        'missing': int(ds[v].isnull().sum()),
                        'param_id': int(ds[v].attrs['GRIB_paramId']) if 'GRIB_paramId' in ds[v].attrs else None,
                        'data_type': ds[v].attrs.get('GRIB_dataType')} for v in ds.data_vars},
                    'coordinates': {c: np.asarray(ds[c].values).astype(str).reshape(-1).tolist()
                                    for c in ds.coords if c not in {'latitude', 'longitude'}}})
                ds.close()
    if not summaries:
        raise ValueError('No NetCDF forecast member found')
    return summaries


def pilot():
    state_path = OUT / 'cams_pilot_state.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    if state.get('state') == 'downloaded':
        if fingerprint(OUT / 'cams_pilot.zip')['sha256'] != state['file']['sha256']:
            raise ValueError('Pilot file changed')
        return state
    if not state:
        name = catalogue()
        request = {'date': ['2024-01-15'], 'time': ['00:00'], 'type': ['forecast'],
            'leadtime_hour': [str(h) for h in range(16, 40)],
            'variable': [name], 'area': [39, 124, 33, 132], 'data_format': 'netcdf_zip'}
        state = {'dataset': DATASET, 'request': request, 'state': 'planned',
            'target_date_kst': '2024-01-16', 'issue_at': '2024-01-15T21:00:00+09:00',
            'nominal_release_at': '2024-01-15T10:00:00Z', 'actual_historical_release_verified': False,
            'scope': 'One-date archive format/lead-time pilot; not model training or independent evaluation'}
        atomic_json(state_path, state)
    if state['state'] in {'submission_uncertain', 'request_rejected'} and not state.get('request_id'):
        return state
    client = make_client()
    try:
        if state.get('request_id'):
            remote = client.client.get_remote(state['request_id'])
        else:
            state['state'] = 'submission_uncertain'
            atomic_json(state_path, state)
            remote = client.retrieve(DATASET, state['request'])
            state.update(request_id=remote.request_id, submitted_at=pd.Timestamp.now(tz='UTC').isoformat())
        status = remote.status
        state['state'] = status
        atomic_json(state_path, state)
        if status != 'successful':
            return state
        result = remote.get_results()
        if result.content_length > 20 * 1024 * 1024:
            raise ValueError('Single-date pilot unexpectedly exceeds 20 MiB')
        target = OUT / 'cams_pilot.zip'
        if target.exists():
            raise FileExistsError('Unregistered pilot exists; do not overwrite')
        part = target.with_suffix('.zip.part')
        result.download(str(part))
        if not zipfile.is_zipfile(part):
            raise ValueError('Expected ZIP NetCDF response')
        part.replace(target)
        state.update(state='downloaded', file=fingerprint(target),
                     retrieved_at=pd.Timestamp.now(tz='UTC').isoformat())
        atomic_json(state_path, state)
    except Exception as exc:
        response = getattr(exc, 'response', None)
        status = getattr(response, 'status_code', None)
        state.update(error_type=type(exc).__name__, http_status=status)
        if status and 400 <= status < 500 and not state.get('request_id'):
            state['state'] = 'request_rejected'
        # Whitelist the existence of a licence requirement, never print exception text.
        state['licence_action_required'] = 'licence' in str(exc).lower() or 'license' in str(exc).lower()
        atomic_json(state_path, state)
    return state


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('action', choices=['pilot'])
    parser.parse_args()
    try:
        state = pilot()
        print(json.dumps({k: state[k] for k in ['state', 'request_id', 'http_status', 'error_type',
                                               'licence_action_required', 'file'] if k in state}, ensure_ascii=True))
    except Exception as exc:
        print(json.dumps({'state': 'stopped', 'error_type': type(exc).__name__}))
        raise SystemExit(1) from None
