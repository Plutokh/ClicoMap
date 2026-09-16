"""Read-only model replay and independent arithmetic audit; never fit or tune."""
import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from clicomap.pipeline.common import DATA, PROCESSED, fingerprint, write_json
from clicomap.pipeline.prediction_intervals import load_bundle, predict_frame


def main(directory):
    bundle = load_bundle(directory)
    point, calibration = bundle['model'], bundle['calibration']
    assert point['train_end'] == '2023-12-31'
    assert calibration['calibration_start'] == '2024-01-01'
    assert calibration['calibration_end'] == '2024-12-31'
    frame = pd.read_parquet(PROCESSED / 'model_improvement/historic_features.parquet')
    for name in ('intraday_historic_lagged', 'firms_harmonized_sgg_lagged'):
        frame = frame.merge(pd.read_parquet(PROCESSED / f'model_improvement/{name}.parquet'),
                            on=['sgg_code', 'date'], how='left', validate='one_to_one')
    cal = frame.loc[frame.training_eligible & frame.date.dt.year.eq(2024)]
    stored_cal = pd.read_parquet(directory / 'calibration_predictions.parquet')
    pd.testing.assert_frame_equal(cal[['sgg_code', 'date']].reset_index(drop=True), stored_cal[['sgg_code', 'date']])
    np.testing.assert_array_equal(cal.pm25.to_numpy(), stored_cal.pm25.to_numpy())
    with threadpool_limits(limits=4):
        reproduced_cal = point['estimator'].predict(cal[point['columns']])
    np.testing.assert_array_equal(reproduced_cal, stored_cal.prediction.to_numpy())
    # Separate sorted-order arithmetic, without the calibration implementation.
    errors = np.sort(np.abs(cal.pm25.to_numpy() - reproduced_cal) / np.sqrt(np.maximum(reproduced_cal, 1)))
    quantiles = {}
    for level in (.90, .95):
        key = str(round(level * 100))
        q = float(errors[math.ceil((len(errors) + 1) * level) - 1])
        assert q == calibration['quantiles'][key]
        quantiles[key] = q
    test = frame.loc[frame.date.dt.year.eq(2025)].copy()
    result = predict_frame(bundle, test[['sgg_code', 'date', *point['columns']]])
    pd.testing.assert_frame_equal(result, pd.read_parquet(directory / 'hindcast_2025_all_rows.parquet'))
    stored = pd.read_parquet(directory / 'evaluation_2025_predictions.parquet')
    eligible = test.loc[test.training_eligible]
    pd.testing.assert_frame_equal(eligible[['sgg_code', 'date']].reset_index(drop=True), stored[['sgg_code', 'date']])
    np.testing.assert_array_equal(eligible.pm25.to_numpy(), stored.pm25.to_numpy())
    joined = stored.merge(result, on=['sgg_code', 'date'], validate='one_to_one', suffixes=('', '_replay'))
    for col in ('prediction', 'lower_90', 'upper_90', 'lower_95', 'upper_95'):
        np.testing.assert_array_equal(joined[col], joined[col + '_replay'])
    report = json.loads((directory / 'evaluation_2025.json').read_text(encoding='utf-8'))
    point_error = stored.prediction.to_numpy() - stored.pm25.to_numpy()
    direct_point = {'rmse': float(np.sqrt(np.mean(point_error ** 2))),
                    'mae': float(np.mean(np.abs(point_error))), 'bias': float(np.mean(point_error)), 'n': len(stored)}
    for name, value in direct_point.items():
        np.testing.assert_allclose(value, report['point_metrics'][name], rtol=0, atol=1e-10)
    checks = {}
    groups = {'overall': stored, 'high_pm': stored.loc[stored.pm25.ge(35)],
              'fire_window_2025_03_22_to_31': stored.loc[stored.date.between('2025-03-22', '2025-03-31')]}
    for key in quantiles:
        checks[key] = {}
        for group, rows in groups.items():
            y, p = rows.pm25.to_numpy(), rows.prediction.to_numpy()
            radius = quantiles[key] * np.sqrt(np.maximum(p, 1))
            lo, hi = np.maximum(0, p - radius), p + radius
            np.testing.assert_array_equal(lo, rows['lower_' + key])
            np.testing.assert_array_equal(hi, rows['upper_' + key])
            coverage = float(((lo <= y) & (y <= hi)).mean())
            width = float((hi - lo).mean())
            saved = report['intervals'][key][group]
            assert len(rows) == saved['n']
            np.testing.assert_allclose([coverage, width], [saved['coverage'], saved['mean_width']], rtol=0, atol=1e-10)
            checks[key][group] = {'coverage': coverage, 'mean_width': width, 'n': len(rows)}
    # An actual inference sample with unknown targets must still reproduce all rows.
    sample = pd.read_parquet(directory / 'example_features_2025_03_26.parquet')
    assert 'pm25' not in sample and 'training_eligible' not in sample
    prediction = predict_frame(bundle, sample)
    pd.testing.assert_frame_equal(prediction, result.loc[result.date.eq('2025-03-26')].reset_index(drop=True))
    audit = {'arithmetic_checks_passed': True, 'saved_predictions_reproduced_exactly': True,
              'quantiles': quantiles, 'point_metrics': direct_point, 'interval_checks': checks,
              'all_requested_rows': len(result), 'evaluated_rows': len(stored),
              'target_free_example_rows': len(prediction), 'fresh_2026_targets_read': False,
              'deployment_approved': False, 'scope': 'Reproducibility check, not new scientific validation',
              'checker': fingerprint(__file__)}
    write_json(directory / 'independent_check.json', audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--bundle', type=Path, default=DATA / 'models/prediction_intervals_v1')
    main(parser.parse_args().bundle)
