"""Development-driven combination of archived CAMS and conditional intervals."""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from . import model_transport_replay as mt
from .common import DATA, ROOT, fingerprint, write_frame, write_json

mr = mt.mr
OUT = DATA / 'models/transport_cqr_v1'
PROTOCOL = ROOT / 'examples/transport_cqr_protocol_v1.json'
METHODS = ('cqr', 'cqr_season_risk')


def quantiles(bundle, rows):
    if rows.date.min() <= pd.Timestamp(bundle['point']['train_end']):
        raise ValueError('Quantile inference must follow training')
    with threadpool_limits(limits=4):
        q = np.column_stack([bundle['quantiles'][a].predict(rows[bundle['point']['columns']]) for a in mr.QUANTILES])
    if not np.isfinite(q).all():
        raise ValueError('Nonfinite quantiles')
    return np.maximum(0, np.sort(q, axis=1))


def predict(bundle, rows):
    result = mt.predict(bundle['point'], rows)
    result['quantiles'] = quantiles(bundle, rows)
    return result


def fold(data, year):
    train = data.loc[data.date.dt.year.lt(year-1) & data.pm25.notna()]
    cal = data.loc[data.date.dt.year.eq(year-1) & data.pm25.notna()]
    test = data.loc[data.date.dt.year.eq(year)]
    point_path = mt.OUT / f'cams_{year}.joblib'
    bundle = {'point':joblib.load(point_path), 'point_source':fingerprint(point_path), 'quantiles':{}}
    assert bundle['point']['columns'] == [*mr.COLUMNS, 'cams_pm25_forecast']
    assert pd.Timestamp(bundle['point']['train_end']) == train.date.max()
    assert pd.Timestamp(bundle['point']['probability_calibration_end']) == cal.date.max()
    with threadpool_limits(limits=4):
        for q in mr.QUANTILES:
            print(f'CAMS quantile {q}, fold {year}', flush=True)
            bundle['quantiles'][q] = mr.estimator(loss='quantile', quantile=q).fit(train[bundle['point']['columns']], train.pm25)
        cp = bundle['point']['estimator'].predict(cal[bundle['point']['columns']])
    path = OUT / f'model_{year}.joblib'
    joblib.dump(bundle, path, compress=3)
    cal_prediction = {'base':cp, 'quantiles':quantiles(bundle, cal)}
    test_prediction = predict(bundle, test.drop(columns='pm25'))
    reference = pd.read_parquet(mt.OUT / f'cams_{year}.parquet')
    pd.testing.assert_frame_equal(test[['sgg_code','date']].reset_index(drop=True), reference[['sgg_code','date']].reset_index(drop=True))
    np.testing.assert_array_equal(test_prediction['base'], reference.prediction.to_numpy())
    reports = {}
    for method in METHODS:
        key = 'cams_' + method
        calibration = mr.calibrate(cal, cal_prediction, 'base', method)
        calibration['model_sha256'] = fingerprint(path)['sha256']
        write_json(OUT / f'{key}_{year}.calibration.json', calibration)
        rows = mr.intervals(test, test_prediction, calibration)
        rows['pm25'] = test.pm25.to_numpy()
        rows['cutoff_control_prediction'] = reference.cutoff_control_prediction.to_numpy()
        write_frame(OUT / f'{key}_{year}.parquet', rows)
        observed = rows.loc[rows.pm25.notna()]
        reports[key] = mr.report(observed)
        reports[key]['rmse_vs_cutoff_95pct_ci'] = mt.paired_week_bootstrap(observed, 'cutoff_control_prediction')
        reports[key]['coverage95_week_bootstrap'] = mr.week_coverage_interval(observed, '95')
        reports[key]['high_coverage95_week_bootstrap'] = mr.week_coverage_interval(observed.loc[observed.pm25.ge(35)], '95')
        print(json.dumps({'year':year, 'candidate':key, 'rmse':reports[key]['point']['rmse'],
            'coverage95':reports[key]['intervals']['95']['overall']['coverage'],
            'width95':reports[key]['intervals']['95']['overall']['mean_width'],
            'high_coverage95':reports[key]['intervals']['95']['high_pm']['coverage']}), flush=True)
    write_json(OUT / f'results_{year}.json', reports)
    return reports


def choose(folds, controls):
    names = ['cams_' + m for m in METHODS]
    def average(records, name, *path):
        values = []
        for group in records.values():
            value = group[name]
            for key in path:
                value = value[key]
            values.append(value)
        return float(np.mean(values))
    eligible = []
    for name in names:
        ok = all(average(folds,name,'point',k) <= average(controls,'cutoff_control','point',k) for k in ['rmse','mae'])
        ok &= average(folds,name,'intervals','95','overall','mean_interval_score') < average(controls,'cutoff_control','intervals','95','overall','mean_interval_score')
        ok &= average(folds,name,'intervals','95','overall','mean_width') <= average(controls,'cutoff_control','intervals','95','overall','mean_width')
        for year, group in folds.items():
            row, ref = group[name], controls[year]['cutoff_control']
            ok &= abs(row['high_point']['bias']) <= abs(ref['high_point']['bias'])
            ni, ci = row['intervals']['95'], ref['intervals']['95']
            ok &= ni['high_pm']['coverage'] >= ci['high_pm']['coverage']
            for new, old in [(ni['overall'],ci['overall']), *[(ni['seasons'][s],ci['seasons'][s]) for s in ci['seasons']]]:
                ok &= new['coverage'] >= min(old['coverage'], .95) - .01
        if ok:
            eligible.append(name)
    selected = min(eligible, key=lambda n:(average(folds,n,'intervals','95','overall','mean_interval_score'),
        average(folds,n,'intervals','95','overall','mean_width'))) if eligible else 'cutoff_control'
    return {'selected':selected, 'eligible':eligible}


def run():
    if OUT.exists():
        raise FileExistsError('Preserve previous conditional transport experiment')
    frozen = json.loads((mt.OUT / 'freeze.json').read_text(encoding='utf-8'))
    for stamp in frozen['files'].values():
        assert fingerprint(ROOT / stamp['source_file'])['sha256'] == stamp['sha256']
    data = mt.load_frame()
    write_json(OUT / 'protocol.json', {'rules':json.loads(PROTOCOL.read_text(encoding='utf-8')),
        'sources':{n:fingerprint(p) for n,p in [('contract',PROTOCOL),('code',Path(__file__)),('transport_code',Path(mt.__file__)),
                    ('interval_code',Path(mr.__file__)),('transport_freeze',mt.OUT/'freeze.json')]}})
    controls = {str(y):json.loads((mt.OUT / f'results_{y}.json').read_text(encoding='utf-8')) for y in [2023,2024]}
    development = {str(y):fold(data,y) for y in [2023,2024]}
    selection = choose(development, controls)
    write_json(OUT / 'selection_before_2025.json', selection)
    final = fold(data,2025)
    write_json(OUT / 'result.json', {'selection':selection, '2025':final, 'completed':True,
        'new_independent_test':False, 'operational_forecast_validated':False, 'deployment_approved':False})
    write_json(OUT / 'freeze.json', {'files':{p.name:fingerprint(p) for p in OUT.iterdir() if p.is_file()},
        'selection':selection, 'deployment_approved':False})


if __name__ == '__main__':
    run()
