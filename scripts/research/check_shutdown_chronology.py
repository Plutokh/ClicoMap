"""Check the 2018 shutdown results using only pre-policy dates for the baseline."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

import pandas as pd

from clicomap.data_access import boryeong_shutdown, samcheonpo_shutdown
from scripts.research.build_boryeong_shutdown import digest, estimate
from scripts.research.build_boryeong_wind import accuracy, bearing_distance, compare_daily, read_era5, sectors


BASELINE = samcheonpo_shutdown.PRE_POLICY_MONTHS


def evaluate_pair(days, spec):
    gap = days['observed'] - days['upstream_or_reverse_site']
    normal = gap.loc['2018-01-01':'2018-02-28']
    early = days.loc[slice(*spec['applied_fit'])]
    evaluation = days.loc[slice(*spec['applied_holdout'])].copy()
    minimum_days = 7
    if len(normal) >= minimum_days and len(early) >= minimum_days:
        normal_gap = normal.mean()
        early_without = (early['upstream_or_reverse_site'] + normal_gap).clip(lower=0)
        shift = min(0.0, (early['observed'] - early_without).mean())
        evaluation['without'] = (evaluation['upstream_or_reverse_site'] + normal_gap).clip(lower=0)
        evaluation['adjusted'] = (evaluation['without'] + shift).clip(lower=0)
        mae = accuracy(evaluation, ['without', 'adjusted'])['mae']
    else:
        mae = {'without': None, 'adjusted': None}
    return {'baseline_days': len(normal), 'calibration_days': len(early), 'holdout_days': len(evaluation), 'mae': mae}


def evaluate(bundle, baseline, wind, wind_path, pair_file):
    inputs_path = bundle / 'inputs.csv'
    model_spec = {**baseline, 'baseline_fit': BASELINE}
    raw = pd.read_csv(inputs_path, index_col='date', parse_dates=['date'])
    model, days = estimate(raw, model_spec)
    geometry = {
        site: dict(zip(('bearing_deg', 'distance_km'), bearing_distance(wind['plant'], wind[site]), strict=True))
        for site in ('target', 'reference')
    }
    alignment = sectors(read_era5(wind_path), geometry, wind)
    comparison, daily = compare_daily(days, alignment, model_spec, wind)
    pair_path = bundle / pair_file
    paired = pd.read_csv(pair_path, index_col='date', parse_dates=['date']).sort_index()
    downwind = paired.loc[paired['exposure'] == 'target_downwind']
    summary = {
        'baseline_observation_days': model['fit_days'],
        'calibration_days': comparison['early_days'],
        'wind_full_exposure_shift': comparison['wind_full_exposure_shift'],
        'outside_baseline_range_days': model['evaluation']['outside_training_range_days'],
        'holdout': comparison['holdout'],
        'wind_error_change_interval': comparison['holdout_improvement_interval'],
        'downwind': {
            source: evaluate_pair(downwind.loc[downwind['wind_source'] == source], model_spec)
            for source in ('isd', 'era5')
        },
        'input_sha256': {
            'daily': sha256(inputs_path.read_bytes().replace(b'\r\n', b'\n')).hexdigest(),
            'hourly_era5': digest(wind_path),
            'pairs': sha256(pair_path.read_bytes().replace(b'\r\n', b'\n')).hexdigest(),
        },
    }
    selected = daily.loc[slice(*baseline['policy']), ['observed', 'without', 'fixed', 'wind_adjusted']]
    series = selected.rename_axis('date').reset_index().to_json(
        orient='records', date_format='iso', date_unit='s', double_precision=10)
    rows = json.loads(series)
    for row in rows:
        row['date'] = row['date'].split('T', 1)[0]
    return summary, rows


def build(boryeong_era5, samcheonpo_era5):
    boryeong, _, _ = boryeong_shutdown.load()
    boryeong_wind, *_ = boryeong_shutdown.load_wind()
    samcheonpo, *_ = samcheonpo_shutdown.load()
    cases = {
        'boryeong': evaluate(boryeong_shutdown.BUNDLE, boryeong, boryeong_wind, boryeong_era5, 'wind-pairs.csv'),
        'samcheonpo': evaluate(samcheonpo_shutdown.BUNDLE, samcheonpo, samcheonpo, samcheonpo_era5, 'pairs.csv'),
    }
    report = {
        'version': samcheonpo_shutdown.CHRONOLOGY_VERSION, 'baseline_fit': BASELINE,
        'applied_fit': samcheonpo['applied_fit'], 'applied_holdout': samcheonpo['applied_holdout'],
        'cases': {key: summary for key, (summary, _) in cases.items()},
    }
    return report, {key: rows for key, (_, rows) in cases.items()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('boryeong_era5', type=Path)
    parser.add_argument('samcheonpo_era5', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--daily-output', type=Path)
    args = parser.parse_args()
    report, daily = build(args.boryeong_era5, args.samcheonpo_era5)
    result = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    args.output.write_text(result, encoding='utf-8', newline='\n')
    if args.daily_output:
        evidence = {'summary_sha256': sha256(result.encode('utf-8')).hexdigest(), 'cases': daily}
        args.daily_output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n',
                                     encoding='utf-8', newline='\n')
