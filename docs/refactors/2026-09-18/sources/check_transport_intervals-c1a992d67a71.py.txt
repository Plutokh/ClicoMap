"""Verify conditional CAMS artifacts, arithmetic, target-free replay and selection."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib
import numpy as np
import pandas as pd

from clicomap.pipeline import model_transport_intervals as mc
from clicomap.pipeline.common import ROOT, fingerprint, write_json


def check():
    frozen = json.loads((mc.OUT / 'freeze.json').read_text(encoding='utf-8'))
    protocol = json.loads((mc.OUT / 'protocol.json').read_text(encoding='utf-8'))
    for stamp in [*frozen['files'].values(), *protocol['sources'].values()]:
        assert fingerprint(ROOT / stamp['source_file'])['sha256'] == stamp['sha256']
    data = mc.mt.load_frame()
    checks = []
    for year in [2023,2024,2025]:
        reports = json.loads((mc.OUT / f'results_{year}.json').read_text(encoding='utf-8'))
        test = data.loc[data.date.dt.year.eq(year)].drop(columns='pm25')
        model_path = mc.OUT / f'model_{year}.joblib'
        bundle = joblib.load(model_path)
        stamp = bundle['point_source']
        assert fingerprint(ROOT / stamp['source_file'])['sha256'] == stamp['sha256']
        prediction = mc.predict(bundle, test)
        for key, report in reports.items():
            rows = pd.read_parquet(mc.OUT / f'{key}_{year}.parquet')
            calibration = json.loads((mc.OUT / f'{key}_{year}.calibration.json').read_text(encoding='utf-8'))
            assert calibration['model_sha256'] == fingerprint(model_path)['sha256']
            replay = mc.mr.intervals(test, prediction, calibration)
            for col in ['prediction','high_pm_probability','lower_90','upper_90','lower_95','upper_95']:
                np.testing.assert_array_equal(replay[col].to_numpy(), rows[col].to_numpy())
            observed = rows.loc[rows.pm25.notna()]
            y, point = observed.pm25.to_numpy(), observed.prediction.to_numpy()
            error = point-y
            np.testing.assert_allclose([np.sqrt(np.mean(error**2)),np.mean(np.abs(error)),np.mean(error)],
                [report['point'][k] for k in ['rmse','mae','bias']],rtol=0,atol=1e-10)
            for level in ['90','95']:
                lo, hi = observed['lower_'+level].to_numpy(), observed['upper_'+level].to_numpy()
                covered = (y>=lo)&(y<=hi)
                alpha = 1-int(level)/100
                score = hi-lo + 2/alpha*(lo-y)*(y<lo) + 2/alpha*(y-hi)*(y>hi)
                recorded = report['intervals'][level]
                np.testing.assert_allclose([covered.mean(),np.mean(hi-lo),score.mean(),covered[y>=35].mean()],
                    [recorded['overall']['coverage'],recorded['overall']['mean_width'],recorded['overall']['mean_interval_score'],
                     recorded['high_pm']['coverage']],rtol=0,atol=1e-9)
            checks.append({'year':year,'candidate':key,'replayed_rows':len(rows),'evaluated_rows':len(observed)})
    development = {str(y):json.loads((mc.OUT/f'results_{y}.json').read_text(encoding='utf-8')) for y in [2023,2024]}
    controls = {str(y):json.loads((mc.mt.OUT/f'results_{y}.json').read_text(encoding='utf-8')) for y in [2023,2024]}
    assert mc.choose(development,controls) == frozen['selection']
    key = frozen['selection']['selected']
    folder = mc.mt.OUT if key == 'cutoff_control' else mc.OUT
    selected = pd.read_parquet(folder / f'{key}_2025.parquet').dropna(subset=['pm25'])
    fire = selected.loc[selected.date.between('2025-03-22','2025-03-31')]
    extreme = selected.loc[selected.pm25.idxmax()]
    write_json(mc.OUT / 'independent_check.json', {'checks':checks,'all_predictions_reproduced_without_targets':True,
        'selection_reproduced':True,'new_independent_test':False,'checker':fingerprint(__file__),
        'selected_fire_window':mc.mr.report(fire),
        'selected_largest_observation':{k:str(extreme[k]) if k in ['sgg_code','date'] else float(extreme[k])
            for k in ['sgg_code','date','pm25','prediction','lower_95','upper_95']},
        'operational_forecast_validated':False})
    print(json.dumps({'checks':len(checks),'selected':key,'passed':True}),flush=True)


if __name__ == '__main__':
    check()
