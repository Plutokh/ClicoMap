"""Independent arithmetic and saved-artifact audit; does not train/select models."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from clicomap.pipeline.common import DATA, PROCESSED, fingerprint, write_json
from clicomap.pipeline.improvement_features import IMPROVED, build_features

OUT = DATA / 'models/improvement_v4'


def direct_metrics(frame):
    errors = frame.prediction.to_numpy() - frame.pm25.to_numpy()
    return {'rmse':float(np.sqrt(np.mean(errors * errors))),
            'mae':float(np.mean(np.abs(errors))), 'bias':float(np.mean(errors)), 'n':len(frame)}


def main():
    frozen = json.loads((OUT / 'freeze.json').read_text())
    hashes = {}
    for name, source in frozen['files'].items():
        hashes[name] = fingerprint(ROOT / source['source_file'])['sha256'] == source['sha256']
    if not all(hashes.values()):
        raise AssertionError('Frozen artifact changed')
    historic = pd.read_parquet(IMPROVED / 'historic_features.parquet')
    fresh = pd.read_parquet(IMPROVED / 'fresh_panel_2026.parquet')
    original = pd.read_parquet(PROCESSED / 'model_panel.parquet')
    tail = original.loc[original.date.ge(fresh.date.min() - pd.Timedelta(days=7))]
    future = build_features(pd.concat([tail,fresh],ignore_index=True))
    if frozen['selected'].get('state','none') != 'none':
        state = pd.concat([pd.read_parquet(IMPROVED / 'intraday_historic_lagged.parquet'),
                           pd.read_parquet(IMPROVED / 'intraday_fresh_lagged.parquet')],ignore_index=True)
        historic = historic.merge(state,on=['sgg_code','date'],how='left',validate='one_to_one')
        future = future.merge(state,on=['sgg_code','date'],how='left',validate='one_to_one')
    if frozen['selected']['fire']:
        fire = pd.read_parquet(IMPROVED / 'firms_harmonized_sgg_lagged.parquet')
        historic = historic.merge(fire,on=['sgg_code','date'],how='left',validate='one_to_one')
        future = future.merge(fire,on=['sgg_code','date'],how='left',validate='one_to_one')
    evaluations = []
    for year, data, artifact, prefix in [(2025,historic,'benchmark_model_2025.joblib','benchmark_2025'),
                                         (2026,future,'model.joblib','fresh_2026')]:
        model = joblib.load(OUT / artifact)
        rows = data.loc[data.training_eligible & data.date.dt.year.eq(year)]
        with threadpool_limits(limits=4):
            predicted = model['estimator'].predict(rows[model['columns']])
        stored = pd.read_parquet(OUT / f'{prefix}_predictions.parquet')
        report = json.loads((OUT / f'{prefix}.json').read_text())
        pd.testing.assert_frame_equal(rows[['sgg_code','date']].reset_index(drop=True),
                                      stored[['sgg_code','date']].reset_index(drop=True))
        np.testing.assert_allclose(predicted,stored.prediction,rtol=0,atol=1e-10)
        np.testing.assert_array_equal(rows.pm25.to_numpy(),stored.pm25.to_numpy())
        manual = direct_metrics(stored)
        for key,value in manual.items():
            if not np.isclose(value,report['overall'][key],rtol=0,atol=1e-10):
                raise AssertionError('Saved score differs from direct arithmetic')
        biggest = stored.assign(absolute_error=(stored.prediction-stored.pm25).abs()).nlargest(8,'absolute_error').copy()
        biggest['date'] = biggest.date.dt.strftime('%Y-%m-%d')
        evaluations.append({'year':year,'manual_metrics':manual,
            'predictions_reproduced':True,'negative_predictions':int(stored.prediction.lt(0).sum()),
            'largest_errors':biggest[['sgg_code','date','pm25','prediction','absolute_error']].to_dict('records'),
            'fixed_gate_failures':report['failures']})
    final = {'calculation_checks_passed':True,'frozen_hashes':hashes,'evaluations':evaluations,
             'scientific_acceptance':False, 'policy_effect_validated':False,
             'note':'Computational reproducibility is not validation of operational forecasts or policy effects'}
    write_json(OUT / 'independent_check.json',final)
    print(json.dumps(final,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
