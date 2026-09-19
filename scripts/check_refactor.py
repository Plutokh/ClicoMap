"""Read-only saved-model replay and refactor provenance verification.

No training or collection. Existing models, protocols and predictions are never
rewritten. Run from root: python scripts/check_refactor.py --output tmp/replay.json
"""
import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib
import numpy as np
import pandas as pd

from clicomap.pipeline import (continuous_anchor as ca, continuous_anchor_blend as cb,
    model_reliability as mr, model_transport_replay as mt, model_transport_intervals as mc,
    season_calibration as sc, season_validation as sv)
from clicomap.pipeline.common import ROOT, DATA, fingerprint, write_json
from clicomap.pipeline.provenance import verify_fingerprint

DIRECTORIES = (mr.OUT, mt.OUT, mc.OUT, sc.OUT, ca.OUT, cb.OUT)
PREDICTION_COLUMNS = ['prediction', 'high_pm_probability', 'lower_90', 'upper_90', 'lower_95', 'upper_95']


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def frozen_stamps(value):
    if isinstance(value, dict):
        if {'source_file', 'sha256'} <= value.keys():
            yield value
        else:
            for item in value.values():
                yield from frozen_stamps(item)
    elif isinstance(value, list):
        for item in value:
            yield from frozen_stamps(item)


def verify_lineage():
    evidence = {}
    for folder in DIRECTORIES:
        for name in ('freeze.json', 'freeze_before_new_season.json', 'protocol.json'):
            path = folder / name
            if not path.exists():
                continue
            for stamp in frozen_stamps(read_json(path)):
                evidence[stamp['source_file']] = verify_fingerprint(stamp)
    sv.verify_freeze()
    return evidence


def replay_saved_models():
    """Compare current code to stored artifacts, including rows without outcomes."""
    stamps = {str(path.relative_to(ROOT)): fingerprint(path)['sha256']
              for folder in DIRECTORIES for path in folder.iterdir() if path.is_file()}
    print('Loading frozen historical predictors', flush=True)
    data = mt.load_frame()
    counts = {}
    for year in (2023, 2024, 2025):
        x = data.loc[data.date.dt.year.eq(year)].drop(columns='pm25')
        selected = read_json(cb.OUT / 'selection_before_2025.json')['selected']
        bundle = joblib.load(cb.OUT / f'{selected}_{year}.joblib')
        actual = cb.predict(bundle, x)
        saved = pd.read_parquet(cb.OUT / f'{selected}_{year}.parquet')
        pd.testing.assert_frame_equal(actual, saved[actual.columns], check_exact=True)
        counts[f'blend/{year}'] = len(actual)
        print(f'Exact blend replay: {year}, {len(actual)} rows', flush=True)

    x = data.loc[data.date.dt.year.eq(2025)].drop(columns='pm25')
    for family in ca.FAMILIES:
        actual = ca.predict(joblib.load(ca.OUT / f'{family}_2025.joblib'), x)
        saved = pd.read_parquet(ca.OUT / f'{family}_2025.parquet')
        pd.testing.assert_frame_equal(actual, saved[actual.columns], check_exact=True)
        counts[f'anchor/{family}/2025'] = len(actual)

    prediction = mr.outputs(joblib.load(mr.OUT / 'model_2025.joblib'), x)
    for key, calibration in read_json(mr.OUT / 'calibrations_2025.json').items():
        actual = mr.intervals(x, prediction, calibration)
        saved = pd.read_parquet(mr.OUT / f'{key}_2025.parquet')
        np.testing.assert_array_equal(actual[PREDICTION_COLUMNS].to_numpy(), saved[PREDICTION_COLUMNS].to_numpy())
        counts[f'reliability/{key}/2025'] = len(actual)

    prediction = mc.predict(joblib.load(mc.OUT / 'model_2025.joblib'), x)
    for key in read_json(mc.OUT / 'results_2025.json'):
        calibration = read_json(mc.OUT / f'{key}_2025.calibration.json')
        actual = mr.intervals(x, prediction, calibration)
        saved = pd.read_parquet(mc.OUT / f'{key}_2025.parquet')
        np.testing.assert_array_equal(actual[PREDICTION_COLUMNS].to_numpy(), saved[PREDICTION_COLUMNS].to_numpy())
        counts[f'transport_cqr/{key}/2025'] = len(actual)

    selections = {}
    development = lambda folder: {str(y): read_json(folder / f'results_{y}.json') for y in (2023, 2024)}
    for name, folder, selected in [('reliability', mr.OUT, mr.select(development(mr.OUT))),
        ('transport', mt.OUT, mt.choose(development(mt.OUT))),
        ('transport_cqr', mc.OUT, mc.choose(development(mc.OUT), development(mt.OUT))),
        ('anchor', ca.OUT, ca.choose(development(ca.OUT))),
        ('blend', cb.OUT, cb.choose(development(cb.OUT)))]:
        assert selected == read_json(folder / 'selection_before_2025.json'), name
        selections[name] = selected
    for name, expected in stamps.items():
        assert fingerprint(ROOT / name)['sha256'] == expected, name
    print(f'Exact saved-model replay: {sum(counts.values())} variant rows', flush=True)
    return {'passed': True, 'saved_model_rows': counts, 'selections': selections,
            'artifact_hashes': stamps, 'artifacts_unchanged': True,
            'new_targets_read': False, 'models_retrained': False,
            'comparison': 'Exact equality to stored predictions, probabilities and 90/95 intervals; counts include multiple variants on the same region/day.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'tmp/refactor-replay.json')
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(DATA.resolve()):
        parser.error('Write the review report outside data/; frozen outputs are read-only')
    evidence = verify_lineage()
    report = replay_saved_models()
    report['lineage'] = evidence
    write_json(args.output, report)


if __name__ == '__main__':
    main()
