"""Export the center-prediction calculation for every archived outlook row."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd

from clicomap.data_access.forecast_implementation import GROUPS, PARAMETERS_FILE, SCHEMA
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook
from scripts.research.compare_timestral_pm25 import ARCHIVE, verify
from scripts.research.reproduce_adopted_high_events import read_panel, trace_region


def flatten(region, trace):
    row = dict(sgg_code=region, **{key: value for key, value in trace.items() if key not in GROUPS})
    for group in GROUPS:
        row.update({f'{group}.{key}': value for key, value in trace[group].items()})
    return row


def build(directory):
    forecasts, observations, evaluation = load_outlook(DataPaths.from_environment())
    archive = forecasts.set_index(['region', 'date']).sort_index()
    if not archive.index.is_unique:
        raise ValueError('Duplicate archived region and date')
    inputs = evaluation['inputs']
    selection = ARCHIVE / 'model_selection.json'
    verify(selection, inputs['selection_sha256'])
    choices = {record['region']: record['selection'] for record in json.loads(selection.read_text(encoding='utf-8'))}
    panel = read_panel(forecasts.region.unique(), observations, inputs['source_sha256'])
    rows = []
    models = {}
    for region, district in panel.groupby('sgg_code', sort=True):
        ledger = archive.loc[region]
        # A forecast can exist for the day after the last available observation.
        # Extend the calendar without adding a measurement for that target.
        if district.date.max() < ledger.index.max():
            district = pd.concat([district, pd.DataFrame({'date': [ledger.index.max()]})], ignore_index=True)
        parameters = {}
        rows.extend(flatten(region, trace) for trace in trace_region(
            district, choices[region], ledger, ledger.index, fit_parameters=parameters))
        if parameters:
            models[region] = dict(method=choices[region]['model'], alpha=choices[region]['alpha'], features=parameters)
    features = pd.DataFrame(rows).rename(columns={'sgg_code': 'region'})
    features['date'] = pd.to_datetime(features.date)
    features = features.set_index(['region', 'date']).sort_index()
    if not features.index.equals(archive.index):
        raise ValueError('Generated keys do not match the archived forecast ledger')
    directory.mkdir(parents=True, exist_ok=True)
    parquet = directory / 'center-traces.parquet'
    staging = directory / 'center-traces.parquet.tmp'
    features.to_parquet(staging, compression='zstd', index=True)
    digest = sha256(staging.read_bytes()).hexdigest()
    parameters_path = directory / (PARAMETERS_FILE + '.tmp')
    parameters_path.write_text(json.dumps(models, separators=(',', ':'), allow_nan=False)+'\n', encoding='utf-8', newline='\n')
    manifest = dict(schema=SCHEMA, source_files=evaluation['files'], selection_sha256=inputs['selection_sha256'],
                    rows=len(features), regions=forecasts.region.nunique(), sha256=digest,
                    ridge_parameters_sha256=sha256(parameters_path.read_bytes()).hexdigest())
    metadata = directory / 'manifest.json.tmp'
    metadata.write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    staging.replace(parquet)
    parameters_path.replace(directory / PARAMETERS_FILE)
    metadata.replace(directory / 'manifest.json')
    return manifest


if __name__ == '__main__':
    settings = argparse.ArgumentParser(description=__doc__)
    settings.add_argument('--output', type=Path, required=True)
    print(json.dumps(build(settings.parse_args().output), indent=2))
