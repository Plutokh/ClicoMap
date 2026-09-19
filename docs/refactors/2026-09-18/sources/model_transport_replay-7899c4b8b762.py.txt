"""Stage 4: archived CAMS concentration, then incremental local GFAS value.

Same cutoff features, chronological folds and Poisson model as the preceding
selected replay control. CAMS embodies transport; GFAS is only an emission proxy.
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from . import model_reliability as mr
from .common import DATA, PROCESSED, ROOT, fingerprint, validate_keys, write_frame, write_json
from .model_improvement import paired_week_bootstrap

OUT = DATA / 'models/transport_replay_v1'
CAMS = PROCESSED / 'forecast_readiness_v1/cams_history/cams_forecast_history.parquet'
GFAS = PROCESSED / 'gfas_v12/features_v1/gfas_historic_lagged.parquet'
EXTRA = {'cutoff_control': [], 'cams': ['cams_pm25_forecast'],
         'cams_gfas': ['cams_pm25_forecast', 'gfas_local_kg_lag2', 'gfas_source_present_lag2']}


def predict(bundle, rows):
    """Inference accepts predictors only and requires both fit periods to have ended."""
    if rows.date.min() <= max(pd.Timestamp(bundle['train_end']), pd.Timestamp(bundle['probability_calibration_end'])):
        raise ValueError('Inference must follow training and probability calibration')
    with threadpool_limits(limits=4):
        point = bundle['estimator'].predict(rows[bundle['columns']])
        probability = bundle['probability'].predict_proba(point.reshape(-1, 1))[:, 1]
    if not np.isfinite(np.column_stack([point, probability])).all():
        raise ValueError('Nonfinite predictions; retain and diagnose failed rows')
    return {'base': point, 'quantiles': None, 'probability': probability}


def load_frame():
    baseline_freeze = json.loads((mr.OUT / 'freeze.json').read_text(encoding='utf-8'))
    if baseline_freeze['selection']['selected_key'] != 'base_scaled':
        raise ValueError('This follow-on protocol is for the selected base_scaled control')
    for stamp in baseline_freeze['files'].values():
        if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
            raise ValueError('Preceding experiment changed')
    meta = json.loads(CAMS.with_suffix('.json').read_text(encoding='utf-8'))
    for stamp in [meta['output'], *[p[k] for p in meta['partitions'] for k in ('source','output','code','boundary')]]:
        if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
            raise ValueError('CAMS lineage changed')
    from .model_gfas import require_ready
    require_ready()
    cams, gfas = pd.read_parquet(CAMS), pd.read_parquet(GFAS)
    for x in (cams, gfas):
        validate_keys(x)
    data = mr.frame().merge(cams[['sgg_code', 'date', 'cams_pm25_forecast']],
                           on=['sgg_code','date'], how='left', validate='one_to_one')
    data = data.merge(gfas[['sgg_code','date','gfas_local_kg_lag2','gfas_source_present_lag2']],
                      on=['sgg_code','date'], how='left', validate='one_to_one')
    if data.cams_pm25_forecast.isna().any():
        raise ValueError('CAMS forecast coverage must be complete before this comparison')
    return data


def fold(data, year):
    train = data.loc[data.date.dt.year.lt(year-1) & data.pm25.notna()]
    cal = data.loc[data.date.dt.year.eq(year-1) & data.pm25.notna()]
    test = data.loc[data.date.dt.year.eq(year)]
    if train.date.max() >= cal.date.min() or cal.date.max() >= test.date.min():
        raise ValueError('Temporal split overlap')
    reference = pd.read_parquet(mr.OUT / f'base_scaled_{year}.parquet')
    pd.testing.assert_frame_equal(test[['sgg_code','date']].reset_index(drop=True), reference[['sgg_code','date']].reset_index(drop=True))
    reports = {}
    for name, extra in EXTRA.items():
        print(f'Transport {name}, fold {year}', flush=True)
        cols = [*mr.COLUMNS, *extra]
        with threadpool_limits(limits=4):
            if name == 'cutoff_control':
                model = joblib.load(mr.OUT / f'model_{year}.joblib')['base']
            else:
                model = mr.estimator(loss='poisson').fit(train[cols], train.pm25)
            cp, tp = model.predict(cal[cols]), model.predict(test[cols])
            probability = LogisticRegression(C=1., random_state=1926).fit(cp.reshape(-1,1), cal.pm25.ge(35))
            p = probability.predict_proba(tp.reshape(-1,1))[:,1]
        if name == 'cutoff_control':
            np.testing.assert_array_equal(tp, reference.prediction.to_numpy())
        bundle_path = OUT / f'{name}_{year}.joblib'
        joblib.dump({'estimator': model, 'probability': probability, 'columns': cols,
                     'train_end': str(train.date.max().date()), 'probability_calibration_end': str(cal.date.max().date())}, bundle_path, compress=3)
        c = mr.calibrate(cal, {'base': cp, 'quantiles': None}, 'base', 'scaled')
        c['model_sha256'] = fingerprint(bundle_path)['sha256']
        write_json(OUT / f'{name}_{year}.calibration.json', c)
        out = mr.intervals(test, {'base': tp, 'quantiles': None, 'probability': p}, c)
        out['pm25'] = test.pm25.to_numpy()
        out['cutoff_control_prediction'] = reference.prediction.to_numpy()
        out['gfas_source_present'] = test.gfas_source_present_lag2.to_numpy()
        write_frame(OUT / f'{name}_{year}.parquet', out)
        observed = out.loc[out.pm25.notna()].copy()
        reports[name] = mr.report(observed)
        reports[name]['rmse_vs_cutoff_95pct_ci'] = paired_week_bootstrap(observed, 'cutoff_control_prediction')
        reports[name]['coverage95_week_bootstrap'] = mr.week_coverage_interval(observed, '95')
        reports[name]['high_coverage95_week_bootstrap'] = mr.week_coverage_interval(observed.loc[observed.pm25.ge(35)], '95')
        reports[name]['requested_rows'] = len(out)
        reports[name]['gfas_unavailable_rows'] = int(observed.gfas_source_present.ne(1).sum())
        reports[name]['probability_method'] = 'Common logistic calibration of point concentration score using the interval calibration year; probability is not used for intervals or point fitting'
        restored = joblib.load(bundle_path)
        replay = predict(restored, test.drop(columns='pm25'))
        np.testing.assert_array_equal(replay['base'], tp)
        np.testing.assert_array_equal(replay['probability'], p)
        print(json.dumps({'candidate':name, 'year':year, 'point':reports[name]['point'],
            'coverage95':reports[name]['intervals']['95']['overall']['coverage'],
            'high_coverage95':reports[name]['intervals']['95']['high_pm']['coverage']}), flush=True)
    write_json(OUT / f'results_{year}.json', reports)
    return reports


def choose(folds):
    def mean(name, *path):
        vals = []
        for f in folds.values():
            value = f[name]
            for key in path:
                value = value[key]
            vals.append(value)
        return float(np.mean(vals))
    eligible = ['cutoff_control']
    for name in ['cams','cams_gfas']:
        ok = all(mean(name, 'point', k) <= mean('cutoff_control', 'point', k) for k in ['rmse','mae'])
        ok &= mean(name, 'intervals','95','overall','mean_interval_score') < mean('cutoff_control','intervals','95','overall','mean_interval_score')
        for f in folds.values():
            c, n = f['cutoff_control'], f[name]
            ok &= abs(n['high_point']['bias']) <= abs(c['high_point']['bias'])
            ok &= n['intervals']['95']['overall']['coverage'] >= min(c['intervals']['95']['overall']['coverage'], .95) - .01
            ok &= n['intervals']['95']['high_pm']['coverage'] >= c['intervals']['95']['high_pm']['coverage']
        if ok:
            eligible.append(name)
    return {'selected': min(eligible, key=lambda n:(mean(n,'point','rmse'), len(EXTRA[n]))), 'eligible':eligible}


def run():
    if OUT.exists():
        raise FileExistsError('Preserve attempted transport experiments')
    data = load_frame()
    write_json(OUT / 'protocol.json', {'sources': {name:fingerprint(path) for name,path in
        [('cams',CAMS),('gfas',GFAS),('cutoff_freeze',mr.OUT/'freeze.json'),('code',Path(__file__)),('shared_code',Path(mr.__file__))]},
        'candidates': EXTRA, 'development': [2023,2024], 'diagnostic': 2025,
        'selection': 'Mean RMSE then fewer features; candidates must not worsen mean RMSE/MAE, must improve 95% interval score, must not worsen each-fold high-PM absolute bias or coverage; overall 95% coverage floor=min(control,0.95)-0.01',
        'coverage_floor_note': 'Prespecified for new transport candidates before fitting; uses nominal coverage to avoid requiring replication of control overcoverage. Does not change the preceding interval experiment selection.',
        'point_and_interval_recipe': 'Preceding selected cutoff Poisson + scaled residual intervals; train 2018..Y-2, calibrate Y-1, evaluate Y',
        'gfAS_missing': 'Keep NaN and source-present flag; retain every target row. No missing-to-zero emissions conversion',
        'scope': 'Historical cutoff replay plus archived CAMS forecast; no exact historical observation version/arrival proof',
        'CAMS_contains_transport': True, 'GFAS_is_emission_proxy_not_transport': True,
        'new_independent_test':False, 'operational_forecast_validated':False, 'deployment_approved':False})
    development = {str(y): fold(data,y) for y in [2023,2024]}
    selection = choose(development)
    write_json(OUT / 'selection_before_2025.json', selection)
    final = fold(data,2025)
    selected = pd.read_parquet(OUT / f'{selection["selected"]}_2025.parquet').dropna(subset=['pm25'])
    report = {'selection':selection, '2025':final, 'fire_window_2025':mr.report(selected.loc[selected.date.between('2025-03-22','2025-03-31')]),
        'completed':True, 'new_independent_test':False, 'operational_forecast_validated':False,
        'deployment_approved':False, 'existing_v4_preserved':True}
    write_json(OUT / 'result.json', report)
    write_json(OUT / 'freeze.json', {'files':{p.name:fingerprint(p) for p in OUT.iterdir() if p.is_file()},
        'selection':selection, 'deployment_approved':False})


if __name__ == '__main__':
    run()
