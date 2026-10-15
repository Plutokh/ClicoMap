"""Offline national audit; new outputs only, no modification of deployed models."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import numpy as np
import pandas as pd
import geopandas as gpd
from clicomap.data_access.paths import DataPaths
from clicomap.research_validation.policy_reliability import (
    VERSION, checked_panel, background_forecast, weather_attribution, event_changes)
from clicomap.planning.evidence_costs import evaluate_cost_ledger, quantity_cost


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--evidence', type=Path, default=ROOT/'data/policy_reliability/2026-10-13')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--regions', nargs='+')
    args = parser.parse_args()
    paths = DataPaths.from_environment()
    if args.output.resolve().is_relative_to(paths.data_root) or args.output.resolve().is_relative_to(args.evidence.resolve()):
        raise ValueError('Audit output must remain outside source/evidence directories')
    args.output.mkdir(parents=True, exist_ok=True)
    code_paths = (Path(__file__),ROOT/'clicomap/research_validation/policy_reliability.py',
        ROOT/'clicomap/research_validation/normal_context.py',ROOT/'clicomap/data_access/policy_history.py',
        ROOT/'clicomap/planning/evidence_costs.py')
    code_at_start = {str(p.relative_to(ROOT)):hash_file(p) for p in code_paths}
    observation_path = paths.processed/'pm25_sgg_daily.parquet'
    weather_path = paths.processed/'weather_sgg_daily.parquet'
    boundary_path = paths.data_root/'static/sgg.geojson'
    panel, quality = checked_panel(pd.read_parquet(observation_path), pd.read_parquet(weather_path))
    selected = sorted(args.regions or panel.sgg_code.unique())
    missing = set(selected) - set(panel.sgg_code)
    if missing:
        raise ValueError(f'Unknown regions: {missing}')
    events = json.loads((args.evidence/'events.json').read_text(encoding='utf-8'))['events']
    models, scores, forecasts, factor_scores, weather_scores, weather_daily, changes, failures = [], [], [], [], [], [], [], []
    for i, region in enumerate(selected):
        local = panel.loc[panel.sgg_code.eq(region)].sort_values('date')
        try:
            model, metrics, predictions = background_forecast(local)
            models.append(dict(region=region, **model))
            scores.append(metrics.assign(region=region))
            forecasts.append(predictions.assign(region=region))
            years = []
            for year in (2022, 2023, 2024, 2025):
                try:
                    weather_model, importance, daily = weather_attribution(local, year)
                except ValueError as exc:
                    failures.append(dict(region=region,stage='weather_attribution',year=year,reason=str(exc)))
                    continue
                weather_scores.append(dict(region=region, **weather_model))
                factor_scores.append(importance.assign(region=region, year=year))
                years.append(daily)
            daily = pd.concat(years, ignore_index=True)
            weather_daily.append(daily.assign(region=region))
            changes.extend(event_changes(daily, events, region))
        except ValueError as exc:
            failures.append(dict(region=region,stage='forecast_or_event',reason=str(exc)))
        if (i+1) % 25 == 0 or i+1 == len(selected):
            print(f'Audited {i+1}/{len(selected)} regions', flush=True)
    if not scores or not weather_daily:
        raise ValueError('No supported regional models; inspect input coverage')
    metrics = pd.concat(scores, ignore_index=True)
    factor_table = pd.concat(factor_scores, ignore_index=True)
    daily = pd.concat(weather_daily, ignore_index=True)
    event_table = pd.DataFrame(changes)
    geo = gpd.read_file(boundary_path).to_crs(5179)
    centroids = geo.geometry.centroid
    lookup = dict(zip(geo.sgg_code.astype(str), range(len(geo))))
    neighbors, nearby = [], []
    for region in selected:
        if region not in lookup:
            continue
        distance = centroids.distance(centroids.iloc[lookup[region]])/1000
        codes = geo.loc[distance.gt(0) & distance.le(75)].assign(distance_km=distance).nsmallest(5, 'distance_km')
        codes = codes.loc[codes.sgg_code.isin(selected)]
        for row in codes.itertuples():
            neighbors.append(dict(region=region, neighbor=row.sgg_code, distance_km=float(row.distance_km),
                method='up_to_5_nearest_centroids_within_75km_not_transport_model'))
        for event in events:
            subset = event_table.loc[event_table.event_id.eq(event['id']) & event_table.region.isin(codes.sgg_code)]
            record = dict(region=region, event_id=event['id'], neighbor_count=len(codes),
                same_announcement_scope_count=int(subset.listed_in_scope.sum()),
                untreated_control_verified=False, spillover_policy_effect_ug_m3=None)
            for field in ('observed_after_minus_before', 'weather_sum_after_minus_before', 'same_calendar_mean_weather_after_minus_before', 'unexplained_residual_after_minus_before'):
                record['neighbor_'+field] = float(subset[field].mean()) if len(subset) == len(codes) and len(codes) and subset[field].notna().all() else None
            nearby.append(record)
    implementation = json.loads((args.evidence/'implementation_records.json').read_text(encoding='utf-8'))
    periods = {(r['sido_prefix'],r['start'],r['end']) for r in implementation if r['evidence_stage'] == 'reported_execution'}
    seasonal = []
    for prefix, start, end in sorted(periods):
        for region in selected:
            if not region.startswith(prefix):continue
            current = daily.loc[daily.region.eq(region) & daily.date.between(start,end)]
            previous_start = pd.Timestamp(start) - pd.DateOffset(years=1)
            previous_end = pd.Timestamp(end) - pd.DateOffset(years=1)
            previous = daily.loc[daily.region.eq(region) & daily.date.between(previous_start,previous_end)]
            required = len(pd.date_range(start,end)); prior_required=len(pd.date_range(previous_start,previous_end))
            row=dict(region=region,start=start,end=end,expected_days=required,available_days=len(current),
                previous_expected_days=prior_required,previous_available_days=len(previous),policy_effect_ug_m3=None)
            for field in ('observed',):
                complete = len(current)==required and len(previous)==prior_required and current[field].notna().all() and previous[field].notna().all()
                row[field+'_current_minus_previous_season']=float(current[field].mean()-previous[field].mean()) if complete else None
            row['weather_adjusted_seasonal_effect'] = None
            row['weather_comparison_note'] = 'Year-specific weather models have different training means; no cross-model normalized effect inferred.'
            seasonal.append(row)
    tables={'forecast_metrics.csv':metrics,'forecast_daily_2025.csv':pd.concat(forecasts,ignore_index=True),
        'weather_factor_importance.csv':factor_table,'weather_model_metrics.csv':pd.DataFrame(weather_scores),
        'weather_daily_2022_2025.csv':daily,'event_changes.csv':event_table,
        'neighbor_changes.csv':pd.DataFrame(nearby),'neighbor_definitions.csv':pd.DataFrame(neighbors),
        'seasonal_changes.csv':pd.DataFrame(seasonal)}
    for name, frame in tables.items():frame.to_csv(args.output/name,index=False,encoding='utf-8-sig')
    costs = json.loads((args.evidence/'public_cost_evidence.json').read_text(encoding='utf-8'))['records']
    ledger = []
    for row in costs:
        if row['id'] not in ('G01','G02'):continue
        ledger.append(dict(id=row['id'],overlap_group=row['id'],category='public_unclassified',
            amount_krw=row['amount_krw'],region='48250',period='2024-01-01/2024-12-31',price_year=2024,
            basis='program_total',source=row['source_url'],stage='settlement'))
    # This is the published annual program outlay, not an incremental emergency
    # intervention. Evaluate accounting only, then explicitly downgrade its scope.
    cost_evaluation = evaluate_cost_ledger(ledger,region='48250',period='2024-01-01/2024-12-31',price_year=2024,basis='program_total',
        required_categories=['public_unclassified','private_resource','time_loss','production_opportunity','resource_saving'])
    cost_evaluation.update(scope='two published annual program settlements; no incremental emergency attribution',
        incremental_intervention_cost_krw=None, annual_program_outlay_krw=cost_evaluation.pop('fiscal_outlay_krw'),
        time_loss_cost_krw=quantity_cost(None,23528,quantity_unit='vehicle_hour',rate_unit='vehicle_hour'),
        note='Price-year 2023 time values cannot be added to 2024 settlements without explicit price conversion; additional vehicle-hours and private costs unavailable.')
    write_json(args.output/'cost_evaluation.json',cost_evaluation)
    comparison = metrics.loc[metrics.group.eq('all')].pivot(index='region',columns='model',values='mae')
    intervals = metrics.loc[metrics.group.eq('all') & metrics.model.eq('selected_pretest')]
    high = metrics.loc[metrics.group.eq('high_training_p80') & metrics.model.eq('selected_pretest')]
    report=dict(version=VERSION,reviewed_on='2026-10-13',quality=quality,modeled_regions=len(models),failures=failures,
        region_equal_weight_mae={c:float(comparison[c].mean()) for c in comparison},
        selected_beats_persistence_count=int(comparison.selected_pretest.lt(comparison.persistence).sum()),
        median_test_interval_coverage=float(intervals.coverage.median()),
        regions_below_90pct_interval_coverage=int(intervals.coverage.lt(.9).sum()),
        median_high_pm_bias=float(high.bias.median()),
        production_enabled=False,policy_effect_validated=False,causal_policy_effect_estimate=None,
        sources={str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p):hash_file(p) for p in (
            observation_path,weather_path,boundary_path,args.evidence/'events.json',args.evidence/'implementation_records.json',
            args.evidence/'public_cost_evidence.json',args.evidence/'social_cost_rates.json')},
        code_sha256=code_at_start,
        code_unchanged_during_run=code_at_start=={str(p.relative_to(ROOT)):hash_file(p) for p in code_paths},
        outputs={name:dict(rows=len(frame),sha256=hash_file(args.output/name)) for name,frame in tables.items()},
        limitations=[
            'Forecast selection uses prior-year H1, calibration prior-year H2, test 2025; inputs are finalized observations and reanalysis with historical release time unverified.',
            '90% empirical residual interval has no exchangeability guarantee for autocorrelated and drifting series; test seasonal coverage is measured, not guaranteed.',
            'Weather model uses same-day reanalysis for retrospective conditional association. Additive contributions and permutation importance are not physical source shares or causal factors.',
            'Policy is triggered by high pollution; regression to mean, foreign transport, unmeasured activity and simultaneous interventions remain in residuals.',
            'Five listed dates are not a complete policy log. January 21/22 windows overlap; missing announcements cannot identify untreated controls.',
            'Neighbors are geometric context, not validated atmospheric transport. Simultaneous policy scopes and contamination prevent causal spillover estimation.',
            'No facility/day dose, traffic exposure denominators or validated multi-species response matrix; never promote background MAE to policy response accuracy.',
            'Native retrieval failed for two additional dates; official ministry article was reviewed through indexed full text. No operating hours or implementation intensity imputed.',
            'Seasonal observations are from city/district aggregates and may differ from official station-weighted metropolitan means; incomplete seasons remain missing.'
        ])
    write_json(args.output/'evaluation.json',report)
    write_json(args.output/'policy_response_readiness.json',dict(
        production_enabled=False,policy_effect_validated=False,
        time_separated_background_audit=True,background_model_regions=len(models),
        interval_coverage_regions_passing_90pct=int(intervals.coverage.ge(.9).sum()),
        daily_facility_or_vehicle_dose_records=0,complete_policy_log=False,
        untreated_comparison_verified=False,independent_multi_species_response_validated=False,
        spatial_transport_validated=False,exact_emergency_incremental_cost_available=False,
        observed_social_cost_quantities_available=False,
        reason='Collect daily implemented intensity/exposure, concurrent measures, independent emissions/concentration scenarios, actual incremental spending and resource quantities before estimating policy-response coefficients or replacing app defaults.'))
    write_json(args.output/'model_selection.json',models)
    print(json.dumps({k:report[k] for k in ['modeled_regions','selected_beats_persistence_count','region_equal_weight_mae','median_test_interval_coverage','regions_below_90pct_interval_coverage','median_high_pm_bias','failures']},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
