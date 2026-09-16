"""Read saved real-data outputs and independently verify scores/provenance.

No retraining or changes to observations. Optional --output saves only the
verification report; --check-raw-event additionally checks the largest 2025
Andong error against its original hourly workbook.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clicomap.pipeline.common import DATA, PROCESSED, ROOT, boundaries, fingerprint, write_json
from clicomap.pipeline.model import ForecastBaseline, calendar_features
from clicomap.pipeline.spatial import weight_matrix
from clicomap.scenarios.assessment import simulate_paired
from clicomap.scenarios.regional import PolicyScenario


def check(raw_event=False):
    directory = DATA / 'models/baseline'
    saved = json.loads((directory / 'validation.json').read_text(encoding='utf-8'))
    panel_quality = json.loads((PROCESSED / 'panel_quality.json').read_text(encoding='utf-8'))
    for item in [saved['data'], *saved['code'], *panel_quality['sources'].values()]:
        assert fingerprint(ROOT / item['source_file'])['sha256'] == item['sha256']
    panel = pd.read_parquet(PROCESSED / 'model_panel.parquet')
    predictions = pd.read_parquet(directory / 'test_predictions.parquet')
    eligible = panel[panel.training_eligible & panel.date.dt.year.eq(saved['test_year'])]
    keys = ['sgg_code', 'date']
    assert not predictions.duplicated(keys).any() and len(eligible) == len(predictions)
    joined = predictions.merge(eligible, on=keys, validate='one_to_one', suffixes=('', '_panel'))
    assert len(joined) == len(predictions)
    np.testing.assert_array_equal(joined.pm25, joined.pm25_panel)
    model = ForecastBaseline.from_artifact(json.loads((directory / 'model.json').read_text(encoding='utf-8')))
    restored = model.predict_diagnostics(joined, allow_unseen=True)
    np.testing.assert_allclose(restored.prediction, joined.prediction, rtol=1e-12, atol=1e-12)
    for flag in ['unseen_region', 'negative_prediction', 'weather_out_of_range', 'prediction_supported']:
        np.testing.assert_array_equal(restored[flag], joined[flag])
    error = joined.prediction - joined.pm25
    manual = {'rmse': float(np.sqrt(np.mean(error**2))), 'mae': float(np.mean(np.abs(error))),
              'bias': float(error.mean()), 'n': len(joined)}
    for name in manual:
        np.testing.assert_allclose(manual[name], saved['all_test_rows'][name], rtol=1e-12)
    joined['error'], joined['abs_error'] = error, error.abs()
    geo = boundaries()
    joined['name'] = joined.sgg_code.map(geo.set_index('sgg_code').sgg_name)
    top = joined.nlargest(12, 'abs_error')[['sgg_code','name','date','pm25','prediction','error']].copy()
    top['date'] = top.date.dt.strftime('%Y-%m-%d')
    daily = joined.groupby('date').agg(pm=('pm25','mean'), prediction=('prediction','mean'),
                                      bias=('error','mean'), mae=('abs_error','mean'), n=('error','size'))
    worst_days = daily.nlargest(8, 'mae').reset_index()
    worst_days['date'] = worst_days.date.dt.strftime('%Y-%m-%d')
    fire = joined.date.between('2025-03-22','2025-03-28') & joined.sgg_code.str.startswith('47')
    components = ((calendar_features(joined,model.origin,model.weather_columns)-model.center)/model.scale).mul(model.coefficients)
    report = {'integrity_and_saved_prediction_checks_passed': True, 'independent_scores': manual,
              'largest_errors': top.to_dict('records'), 'worst_days': worst_days.to_dict('records'),
              'negative_prediction_components': components.groupby(joined.negative_prediction).mean().rename(index={False:'nonnegative',True:'negative'}).to_dict('index'),
              'negative_prediction_weather': joined.groupby('negative_prediction')[model.weather_columns].mean().rename(index={False:'nonnegative',True:'negative'}).to_dict('index'),
              'native_unit_slopes': (model.coefficients/model.scale).to_dict(),
              'diagnostic_event_window': {
                  'definition': '2025-03-22..28, fixed-boundary code prefix 47; post-hoc diagnostic, not smoke attribution',
                  'rows': int(fire.sum()), 'squared_error_share': float(error[fire].pow(2).sum()/error.pow(2).sum()),
                  'all_days_retained_in_official_scores': True}}
    if raw_event:
        case = joined[joined.sgg_code.eq('47170') & joined.date.eq('2025-03-26')].iloc[0]
        source = ROOT / case.source_file_pm
        assert fingerprint(source)['sha256'] == case.source_sha256_pm
        raw = pd.read_excel(source, engine='calamine', usecols=['지역','망','측정소코드','측정일시','PM25'])
        rows = raw[raw['측정일시'].astype(str).str.startswith('20250326') &
                   raw['지역'].eq('경북 안동시') & raw['망'].eq('도시대기')]
        assert len(rows) == 24 and rows['측정소코드'].nunique() == 1 and rows.PM25.notna().all()
        np.testing.assert_allclose(rows.PM25.mean(),case.pm25,rtol=1e-12)
        report['raw_event_check'] = {'source':fingerprint(source), 'region':'47170','date':'2025-03-26',
                                    'valid_hours':len(rows),'hourly_max':float(rows.PM25.max()),
                                    'daily_mean':float(rows.PM25.mean()),'prediction':float(case.prediction),
                                    'interpretation':'Aggregation matches original; instrument quality and causal smoke fraction not independently established'}
    edges = pd.read_parquet(PROCESSED / 'spatial_edges.parquet')
    wind = pd.read_parquet(PROCESSED / 'weather_sgg_daily.parquet',columns=['sgg_code','date','u10_ms','v10_ms'])
    codes = geo.sgg_code.tolist()
    checks = []
    for year in range(2018,2026):
        for month in (1,4,7,10):
            day = pd.Timestamp(year,month,15)
            selected = wind[wind.date.eq(day)]
            weights, flags = weight_matrix(edges,codes,selected)
            assert len(selected) == len(codes) and np.isfinite(weights).all() and (weights >= 0).all()
            assert np.diag(weights).sum() == 0
            np.testing.assert_allclose(weights.sum(axis=1)[~flags.isolated],1,atol=1e-12)
            checks.append({'date':str(day.date()),'fallback_regions':int(flags.weather_fallback.sum())})
    capss = pd.read_parquet(PROCESSED / 'capss_sector_yearly.parquet')
    policy = PolicyScenario('ev_transition',('11110',),'2024-01-01','2024-12-31',20.,pollutants=('NOx',))
    a = simulate_paired(capss,edges,codes,[policy],'2024-01-15',2023,weather=wind[wind.date.eq('2024-01-15')])
    b = simulate_paired(capss,edges,codes,[policy],'2024-01-15',2023)
    np.testing.assert_allclose(a.delta_emission_tpy,b.delta_emission_tpy)
    assert not np.allclose(a.neighbor_emission_exposure_tpy,b.neighbor_emission_exposure_tpy)
    assert a.delta_pm25.isna().all() and a.result_status.eq('assumption_only').all()
    report['spatial_checks'] = {'sampled_days':checks, 'paired_example_date':'2024-01-15',
                                'paired_example_target':'11110','example_is_assumption':True,
                                'fallback_with_weather':int(a.weather_fallback.sum()),
                                'fallback_without_weather':int(b.weather_fallback.sum()),
                                'pattern_changed':True,'policy_effect_still_unvalidated':True}
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--check-raw-event',action='store_true')
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    result = check(args.check_raw_event)
    if args.output:
        write_json(args.output,result)
    print(json.dumps({'checks_passed':True,'scores':result['independent_scores'],
                      'raw_event_checked':args.check_raw_event,'output':str(args.output) if args.output else None},indent=2))
