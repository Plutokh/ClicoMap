"""Reproduce saved replay predictions and independently recompute key metrics."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib
import numpy as np
import pandas as pd

from clicomap.pipeline import model_reliability as mr
from clicomap.pipeline.common import ROOT, fingerprint, write_json


def check(directory=mr.OUT):
    directory = Path(directory)
    frozen = json.loads((directory / 'freeze.json').read_text(encoding='utf-8'))
    for stamp in frozen['files'].values():
        if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
            raise ValueError('Saved experiment changed')
    protocol = json.loads((directory / 'protocol.json').read_text(encoding='utf-8'))
    for name in ['code', 'source_history', 'base_cache', 'contract']:
        stamp = protocol[name]
        if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
            raise ValueError('Protocol source changed')
    data = mr.frame()
    checks = []
    for year in [2023, 2024, 2025]:
        results = json.loads((directory / f'results_{year}.json').read_text(encoding='utf-8'))
        for key, recorded in results.items():
            rows = pd.read_parquet(directory / f'{key}_{year}.parquet')
            q = rows.loc[rows.pm25.notna()]
            err = q.prediction.to_numpy() - q.pm25.to_numpy()
            for name, actual in [('rmse', np.sqrt(np.mean(err ** 2))), ('mae', np.mean(np.abs(err))), ('bias', np.mean(err))]:
                np.testing.assert_allclose(actual, recorded['point'][name], rtol=0, atol=1e-10)
            for level in ['90', '95']:
                lo, hi, y = q['lower_' + level].to_numpy(), q['upper_' + level].to_numpy(), q.pm25.to_numpy()
                covered = (y >= lo) & (y <= hi)
                overall = recorded['intervals'][level]['overall']
                np.testing.assert_allclose([covered.mean(), np.mean(hi - lo)],
                    [overall['coverage'], overall['mean_width']], rtol=0, atol=1e-10)
                high = y >= 35
                np.testing.assert_allclose(covered[high].mean(), recorded['intervals'][level]['high_pm']['coverage'], rtol=0, atol=1e-10)
            checks.append({'year': year, 'variant': key, 'rows': len(q), 'independent_arithmetic': True})
    selection = frozen['selection']
    bundle = joblib.load(directory / 'model_2025.joblib')
    test = data.loc[data.date.dt.year.eq(2025)].copy()
    predicted = mr.outputs(bundle, test.drop(columns='pm25'))
    saved_cal = json.loads((directory / 'calibrations_2025.json').read_text(encoding='utf-8'))
    key = selection['selected_key']
    assert saved_cal[key]['model_sha256'] == fingerprint(directory / 'model_2025.joblib')['sha256']
    recalculated = mr.intervals(test.drop(columns='pm25'), predicted, saved_cal[key])
    original = pd.read_parquet(directory / f'{key}_2025.parquet')
    for col in ['prediction', 'high_pm_probability', 'lower_90', 'upper_90', 'lower_95', 'upper_95']:
        np.testing.assert_array_equal(recalculated[col].to_numpy(), original[col].to_numpy())
    development = {str(y): json.loads((directory / f'results_{y}.json').read_text(encoding='utf-8')) for y in [2023, 2024]}
    assert mr.select(development) == selection
    result = {'checks': checks, 'selected_2025_all_rows_roundtrip_exact': True,
              'roundtrip_rows': len(test), 'selection_reproduced': True,
              'new_targets_read': False, 'operational_forecast_validated': False}
    write_json(directory / 'independent_check.json', result)
    print(json.dumps({'metric_checks': len(checks), 'roundtrip_rows': len(test), 'passed': True}))


if __name__ == '__main__':
    check()
