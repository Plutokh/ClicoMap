"""Independent arithmetic, artifact lineage, target-free replay and selection checks."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib
import numpy as np
import pandas as pd

from clicomap.pipeline import model_transport_replay as mt
from clicomap.pipeline.common import ROOT, fingerprint, write_json


def check():
    frozen = json.loads((mt.OUT / 'freeze.json').read_text(encoding='utf-8'))
    protocol = json.loads((mt.OUT / 'protocol.json').read_text(encoding='utf-8'))
    for stamp in [*frozen['files'].values(), *protocol['sources'].values()]:
        if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
            raise ValueError('Frozen artifact/source changed')
    data = mt.load_frame()
    checks = []
    for year in [2023, 2024, 2025]:
        results = json.loads((mt.OUT / f'results_{year}.json').read_text(encoding='utf-8'))
        test = data.loc[data.date.dt.year.eq(year)].drop(columns='pm25')
        for name, recorded in results.items():
            rows = pd.read_parquet(mt.OUT / f'{name}_{year}.parquet')
            q = rows.loc[rows.pm25.notna()]
            error = q.prediction.to_numpy() - q.pm25.to_numpy()
            for key, value in [('rmse', np.sqrt(np.mean(error ** 2))), ('mae', np.mean(np.abs(error))), ('bias', np.mean(error))]:
                np.testing.assert_allclose(value, recorded['point'][key], rtol=0, atol=1e-10)
            for level in ['90', '95']:
                lo, hi, y = (q[c].to_numpy() for c in ['lower_' + level, 'upper_' + level, 'pm25'])
                coverage = (lo <= y) & (y <= hi)
                np.testing.assert_allclose([coverage.mean(), np.mean(hi - lo), coverage[y >= 35].mean()],
                    [recorded['intervals'][level]['overall']['coverage'], recorded['intervals'][level]['overall']['mean_width'],
                     recorded['intervals'][level]['high_pm']['coverage']], rtol=0, atol=1e-10)
            np.testing.assert_allclose(np.mean((q.high_pm_probability.to_numpy() - (q.pm25.to_numpy() >= 35)) ** 2),
                                       recorded['probability']['brier'], rtol=0, atol=1e-10)
            model_path = mt.OUT / f'{name}_{year}.joblib'
            bundle = joblib.load(model_path)
            cal = json.loads((mt.OUT / f'{name}_{year}.calibration.json').read_text(encoding='utf-8'))
            assert cal['model_sha256'] == fingerprint(model_path)['sha256']
            replay = mt.mr.intervals(test, mt.predict(bundle, test), cal)
            for col in ['prediction', 'high_pm_probability', 'lower_90', 'upper_90', 'lower_95', 'upper_95']:
                np.testing.assert_array_equal(replay[col].to_numpy(), rows[col].to_numpy())
            checks.append({'year': year, 'candidate': name, 'evaluated_rows': len(q), 'replayed_rows': len(rows)})
    development = {str(y): json.loads((mt.OUT / f'results_{y}.json').read_text(encoding='utf-8')) for y in [2023, 2024]}
    assert mt.choose(development) == frozen['selection']
    write_json(mt.OUT / 'independent_check.json', {'checks': checks, 'selection_reproduced': True,
        'all_predictions_reproduced_without_targets': True, 'new_targets_read': False,
        'operational_forecast_validated': False, 'checker': fingerprint(__file__)})
    print(json.dumps({'checks': len(checks), 'passed': True}), flush=True)


if __name__ == '__main__':
    check()
