"""Verify a completed GFAS comparison without fitting or reading 2026 targets."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from clicomap.pipeline import model_gfas as mg
from clicomap.pipeline.common import PROCESSED, fingerprint, write_json


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def check_stamps(value):
    if isinstance(value, dict):
        if 'source_file' in value and 'sha256' in value:
            assert fingerprint(ROOT / value['source_file'])['sha256'] == value['sha256'], value['source_file']
        for item in value.values():
            check_stamps(item)
    elif isinstance(value, list):
        for item in value:
            check_stamps(item)


def metrics(frame, column='prediction'):
    error = frame[column].to_numpy(dtype=float) - frame.pm25.to_numpy(dtype=float)
    assert len(error) and np.isfinite(error).all()
    return {'n': len(frame), 'rmse': float(np.sqrt(np.mean(error ** 2))),
            'mae': float(np.mean(np.abs(error))), 'bias': float(np.mean(error))}


def check_metrics(frame, reported, column='prediction'):
    direct = metrics(frame, column)
    for name, value in direct.items():
        np.testing.assert_allclose(value, reported[name], rtol=0, atol=1e-10)
    return direct


def ordered(frame):
    assert not frame.duplicated(['sgg_code', 'date']).any()
    return frame.sort_values(['date', 'sgg_code']).reset_index(drop=True)


def check_fold(path, control_path, report, config, source):
    stored, control = ordered(pd.read_parquet(path)), ordered(pd.read_parquet(control_path))
    pd.testing.assert_frame_equal(stored[['sgg_code', 'date', 'pm25']], control[['sgg_code', 'date', 'pm25']], check_exact=True)
    np.testing.assert_array_equal(stored.v4_prediction, control.prediction)
    assert np.isfinite(stored.prediction).all() and stored.prediction.ge(0).all()
    inputs = stored[['sgg_code', 'date']].merge(source, on=['sgg_code', 'date'], how='left', validate='one_to_one')
    use = inputs.gfas_source_present_lag2.eq(1) & np.isfinite(inputs[config['gfas_columns']]).all(axis=1)
    np.testing.assert_array_equal(stored.gfas_used, use)
    np.testing.assert_array_equal(stored.loc[~use, 'prediction'], control.loc[~use, 'prediction'])
    assert int((~use).sum()) == report['fallback_rows']
    assert int(use.sum()) == report['gfas_rows']
    direct = check_metrics(stored, report['overall'])
    check_metrics(stored, report['v4_same_rows'], 'v4_prediction')
    high = stored.loc[stored.pm25.ge(35)]
    check_metrics(high, report['high_pm'])
    check_metrics(stored.loc[use], report['common_gfas_support']['candidate'])
    check_metrics(stored.loc[use], report['common_gfas_support']['v4'], 'v4_prediction')
    assert report['n'] == len(stored) and report['days'] == stored.date.nunique()
    assert report['failures'] == [key for key, passed in report['criteria'].items() if not passed]
    return {'artifact': fingerprint(path), 'metrics': direct, 'high_pm': metrics(high),
            'control_metrics': metrics(control), 'fallback_rows': int((~use).sum()),
            'population_targets_and_fallback_exact': True}, stored


def main():
    out = mg.OUT
    result = read(out / 'result.json')  # Must be complete before verification.
    protocol, selection = read(out / 'candidate_protocol.json'), read(out / 'selection.json')
    check_stamps(protocol)
    control_freeze, ready = mg.verified_control(), mg.require_ready()
    completed_audit = read(PROCESSED / 'gfas_v12/audit_v2/completion_status.json')
    assert completed_audit['phase'] == 'complete'
    check_stamps(completed_audit)
    assert protocol['fresh_2026_not_read_in_this_experiment'] and protocol['no_2025_scores_in_selection']
    source = pd.read_parquet(mg.gf.OUT / 'gfas_historic_lagged.parquet')
    experiments = read(out / 'development.json')
    records, ranks, table = [], [], []
    assert [e['config']['name'] for e in experiments] == ['v4_control', 'gfas_local', 'gfas_spatial']
    for experiment in experiments:
        config, fold_rmse, failures = experiment['config'], [], 0
        assert [fold['year'] for fold in experiment['folds']] == [2023, 2024]
        for fold in experiment['folds']:
            year, report = fold['year'], fold['report']
            control_path = ROOT / protocol['control_predictions'][str(year)]['source_file']
            if config['name'] == 'v4_control':
                stored = pd.read_parquet(control_path)
                direct = check_metrics(stored, report['overall'])
                check_metrics(stored.loc[stored.pm25.ge(35)], report['high_pm'])
            else:
                proof, stored = check_fold(out / f'{config["name"]}_{year}_predictions.parquet',
                                          control_path, report, config, source)
                proof.update(candidate=config['name'], year=year)
                records.append(proof)
                direct = proof['metrics']
            fold_rmse.append(direct['rmse'])
            failures += len(report['failures'])
            table.append({'candidate': config['name'], 'year': year, **direct,
                          'high_pm_rmse': report['high_pm']['rmse'], 'high_pm_bias': report['high_pm']['bias'],
                          'failed_gates': len(report['failures'])})
        ranks.append((failures, float(np.mean(fold_rmse)), config['name']))
    # Stable order ensures v4 wins an exact tie without consulting 2025 metrics.
    chosen = min(ranks, key=lambda row: row[:2])
    assert chosen[2] == selection['selected']['name'] == result['selected']
    np.testing.assert_allclose(chosen[:2], selection['rank'], rtol=0, atol=1e-12)
    extra, replay = [], None
    if chosen[2] != 'v4_control':
        config = selection['selected']
        frozen = read(out / 'freeze.json')
        check_stamps(frozen)
        for label in ['benchmark_2025', 'spatial_2025']:
            report = read(out / f'{label}.json')
            proof, stored = check_fold(out / f'{label}_predictions.parquet',
                mg.CONTROL / f'{label}_predictions.parquet', report, config, source)
            proof['evaluation'] = label
            extra.append(proof)
        benchmark = ordered(pd.read_parquet(out / 'benchmark_2025_predictions.parquet'))
        event = ordered(pd.read_parquet(out / 'fire_window_2025_predictions.parquet'))
        expected = benchmark.loc[benchmark.date.between('2025-03-22', '2025-03-31')].reset_index(drop=True)
        pd.testing.assert_frame_equal(event[expected.columns], expected, check_exact=True)
        event_report = read(out / 'fire_window_2025.json')
        check_metrics(event, event_report['candidate'])
        check_metrics(event, event_report['v4'], 'v4_prediction')
        base = pd.read_parquet(ROOT / protocol['base_features']['source_file'])
        assert base.date.max() < pd.Timestamp('2026-01-01')
        for path in [mg.STATE, mg.FIRE, mg.gf.OUT / 'gfas_historic_lagged.parquet']:
            base = base.merge(pd.read_parquet(path), on=['sgg_code', 'date'], how='left', validate='one_to_one')
        rows = base.loc[base.training_eligible & base.date.dt.year.eq(2025)].copy()
        pd.testing.assert_frame_equal(ordered(rows[['sgg_code', 'date', 'pm25']]),
                                      benchmark[['sgg_code', 'date', 'pm25']], check_exact=True)
        model = joblib.load(out / 'benchmark_model_2025.joblib')
        assert model['train_end'] == '2024-12-31'
        expected_columns = control_freeze['feature_columns'] + config['gfas_columns'] + ['gfas_source_present_lag2']
        assert set(model['columns']) == set(expected_columns)
        with threadpool_limits(limits=4):
            raw = model['estimator'].predict(rows[model['columns']])
        repeat = ordered(rows[['sgg_code', 'date']].assign(prediction=raw))
        used = benchmark.gfas_used.to_numpy()
        prediction = np.where(used, repeat.prediction, benchmark.v4_prediction)
        np.testing.assert_allclose(prediction, benchmark.prediction, rtol=0, atol=1e-10)
        final = joblib.load(out / 'model.joblib')
        assert final['train_end'] == '2025-12-31' and final['columns'] == frozen['feature_columns']
        assert final['config'] == config and not final['operational_forecast_validated']
        assert not frozen['deployment_approved'] and not frozen['full_acceptance']
        replay = {'benchmark_rows': len(rows), 'saved_benchmark_predictions_reproduced': True,
                  'feature_columns': len(model['columns']), 'final_train_rows': final['train_rows'],
                  'final_train_end': final['train_end'], 'benchmark_train_rows': model['train_rows'],
                  'benchmark_train_end': model['train_end'], 'final_roundtrip_exact': frozen['roundtrip_exact']}
    else:
        assert not (out / 'model.joblib').exists()
    pd.DataFrame(table).to_csv(out / 'comparison_summary.csv', index=False)
    evidence = {p.name: fingerprint(p) for p in out.iterdir()
                if p.suffix in ['.json', '.parquet', '.joblib', '.csv'] and p.name != 'independent_check.json'}
    audit = {'checked_at': pd.Timestamp.now(tz='UTC').isoformat(), 'all_checks_passed': True,
             'selected': chosen[2], 'development_ranks': ranks, 'development_checks': records,
             'diagnostic_checks': extra, 'saved_model_replay': replay, 'artifacts': evidence,
             'v4_frozen_hashes_unchanged': len(control_freeze['files']),
             'gfas_feature_rows': ready['rows'], 'source_absent_rows': ready['source_absent_rows'],
             'new_independent_test': False, 'fresh_2026_read': False, 'model_refit': False,
             'checker': fingerprint(__file__), 'scope': 'Artifact and arithmetic verification, not operational validation'}
    write_json(out / 'independent_check.json', audit)
    print(json.dumps({k: v for k, v in audit.items() if k not in ['artifacts', 'development_checks', 'diagnostic_checks']}))


if __name__ == '__main__':
    main()
