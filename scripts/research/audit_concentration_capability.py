"""Offline inventory, annual joins and executable policy-response capability audit.

Run: .venv-policy/Scripts/python.exe scripts/research/audit_concentration_capability.py
Writes a new directory under tmp; never retrains models or edits source data.
Only load the repository's trusted local joblib artifacts.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import joblib
import numpy as np
import pandas as pd

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.planning_inputs import load_planning_inputs
from clicomap.pipeline import continuous_anchor as ca, continuous_anchor_blend as blend
from clicomap.pipeline.common import WEATHER_COLUMNS
from clicomap.research_validation.concentration_capability import (
    annual_context, forecast_input_audit, policy_mass_coverage)
from clicomap.scenarios.assessment import simulate_paired
from clicomap.scenarios.regional import PolicyScenario, POLLUTANTS
from clicomap.scenarios.response_curve import RegionalResponseCurve

DATA = ROOT / 'clicomap/data'
PROCESSED = DATA / 'processed'
FORECAST = DATA / 'models/continuous_anchor_blend_v1'
CURVE = PROCESSED / 'lassocmaq_pilot_v2'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_paths():
    return [DATA / 'static/sgg.geojson',
            *[PROCESSED / name for name in ('pm25_sgg_daily.parquet', 'weather_sgg_daily.parquet',
                'capss_sector_yearly.parquet', 'spatial_edges.parquet', 'model_panel.parquet')],
            *[FORECAST / name for name in ('additive_50_2025.joblib', 'additive_50_2025.parquet',
                'model_2026.joblib', 'verification/inference_example_2025.parquet',
                'verification/inference_expected_2025.parquet')],
            DATA / 'models/baseline/model.json',
            *[DATA / f'models/improvement_v{i}/model.joblib' for i in range(1, 5)],
            CURVE / 'response_bundle.json', CURVE / 'province_response_all_rates.csv',
            ROOT / 'clicomap/research_validation/concentration_capability.py', Path(__file__),
            *[ROOT / f'clicomap/pipeline/{name}.py' for name in (
                'continuous_anchor', 'continuous_anchor_blend', 'model_reliability')],
            *[ROOT / f'clicomap/scenarios/{name}.py' for name in ('assessment', 'regional', 'response_curve')]]


def feature_rows():
    rows = []

    def append(name, columns, role):
        for column in columns:
            rows.append(dict(model=name, feature=column, role=role,
                is_capss_mass=column in POLLUTANTS.values(),
                is_direct_era5=column in WEATHER_COLUMNS))

    baseline = json.loads((DATA / 'models/baseline/model.json').read_text(encoding='utf-8'))
    append('weather_OLS', baseline['coefficients'], 'historical_weather_baseline')
    for i in range(1, 5):
        saved = joblib.load(DATA / f'models/improvement_v{i}/model.joblib')
        append(f'improvement_v{i}', saved['columns'], 'historical_prediction_research')
    for name in ('additive_50_2025', 'model_2026'):
        saved = joblib.load(FORECAST / f'{name}.joblib')
        append(name + '/reference', saved['reference']['point']['columns'], 'cutoff_forecast')
        append(name + '/component', saved['component']['columns'], 'cutoff_forecast_with_derived_anchor')
    return pd.DataFrame(rows)


def curve_replay():
    curve = RegionalResponseCurve.load(CURVE / 'response_bundle.json')
    original = pd.read_csv(CURVE / 'province_response_all_rates.csv', dtype={'sido_code': str})
    expected = original.loc[original.scenario_role.eq('heldout')].copy()
    if expected.duplicated(['sido_code', 'reduction']).any() or len(expected) != 51:
        raise ValueError('Expected 51 unique held-out curve comparisons')
    rows = []
    for rate, block in expected.groupby('reduction'):
        computed = {r['receptor_id']: r['delta_ug_m3'] for r in curve.compare(0., rate)['results']}
        for row in block.itertuples():
            rows.append(dict(region=row.sido_code, reduction=rate, stored_delta=row.delta_ug_m3,
                             replay_delta=computed[row.sido_code], error=computed[row.sido_code]-row.delta_ug_m3))
    checks = {}
    for name, kwargs in [('annual', {'period': 'annual_mean'}),
                         ('individual_city', {'source_region_id': '44180'}),
                         ('nox_only', {'pollutant_mode': 'NOx'})]:
        try:
            curve.compare(0., .2, **kwargs)
        except ValueError:
            checks[name + '_rejected'] = True
        else:
            raise AssertionError(f'Unsupported {name} accepted by response curve')
    same = curve.compare(.1, .1)['results']
    forward = curve.compare(.1, .3)['results']
    backward = curve.compare(.3, .1)['results']
    assert all(r['delta_ug_m3'] == 0 for r in same)
    assert all(a['delta_ug_m3'] == -b['delta_ug_m3'] for a, b in zip(forward, backward))
    table = pd.DataFrame(rows)
    summary = dict(heldout_comparisons=len(table),
        max_interpolation_error_ug_m3=float(table.error.abs().max()),
        mean_interpolation_error_ug_m3=float(table.error.abs().mean()),
        source_region=curve.bundle['source_region_id'], source_sector=curve.bundle['source_sector'],
        period=curve.bundle['period'], receptors=len(curve.bundle['receptor_ids']),
        source_conditions=curve.bundle['conditions'], checks=checks,
        policy_effect_validated=False,
        interpretation='Replays the same stored emulator; not independent atmospheric or causal validation.')
    return summary, table, pd.DataFrame(forward)


def emissions_replay(inputs):
    # Explicit hypothetical policy with actual inventory and weather. These
    # percentages are probes, not recommended efficiencies or observed actions.
    base_year = int(inputs.capss.year.max())
    date = pd.Timestamp(base_year + 1, 1, 1)
    target = '44210'
    if target not in inputs.codes:
        raise ValueError('Audit target is absent from fixed boundary')
    weather = inputs.weather.loc[pd.to_datetime(inputs.weather.date).eq(date)]
    rows = []
    for rate in (0, 10, 20, 30):
        policy = PolicyScenario('industrial_control', (target,), str(date.date()), str(date.date()),
            rate, pollutants=('NOx',), assumption_note='Hypothetical capability probe; not observed policy')
        result = simulate_paired(inputs.capss, inputs.edges, inputs.codes, [policy], date,
                                 base_year, 'NOx', weather=weather)
        selected = result.loc[result.sgg_code.eq(target)].iloc[0]
        rows.append(dict(region=target, date=str(date.date()), inventory_year=base_year,
            assumed_reduction_pct=rate, reference_emission_tpy=float(selected.reference_emission_tpy),
            alternative_emission_tpy=float(selected.scenario_emission_tpy),
            delta_emission_tpy=float(selected.delta_emission_tpy),
            delta_pm25=None if pd.isna(selected.delta_pm25) else float(selected.delta_pm25),
            weather_fallback=bool(selected.weather_fallback), policy_effect_validated=False))
    table = pd.DataFrame(rows)
    assert table.delta_pm25.isna().all()
    assert table.delta_emission_tpy.iloc[0] == 0 and table.delta_emission_tpy.iloc[-1] < 0
    return table


def run(output):
    output = output.resolve()
    if not output.is_relative_to(ROOT / 'tmp'):
        raise ValueError('Choose a fresh output directory under the repository tmp directory')
    output.mkdir(parents=True, exist_ok=False)
    paths = source_paths()
    stamps = {str(p.relative_to(ROOT)).replace('\\', '/'): sha(p) for p in paths}
    inputs = load_planning_inputs(DataPaths(DATA, output))
    pm = pd.read_parquet(PROCESSED / 'pm25_sgg_daily.parquet',
                         columns=['sgg_code', 'date', 'pm25', 'quality_flag'])
    met = pd.read_parquet(PROCESSED / 'weather_sgg_daily.parquet',
                          columns=['sgg_code', 'date', *WEATHER_COLUMNS])
    annual, excluded = annual_context(pm, met, inputs.capss, inputs.codes)
    policy_coverage = policy_mass_coverage(inputs.capss, inputs.codes)
    policy_summary = policy_coverage.groupby(['year', 'policy_type', 'pollutant']).agg(
        regions=('sgg_code', 'size'), accepted_regions=('engine_accepts_policy_mass', 'sum')).reset_index()
    yearly = annual.groupby('year').agg(
        boundary_regions=('sgg_code', 'size'), observed_region_days=('pm_valid_days', 'sum'),
        regions_with_75pct_observation=('pm_coverage_at_least_75pct', 'sum'),
        weather_region_days=('weather_valid_days', 'sum'), capss_regions=('has_reported_capss', 'sum'),
        regions_with_joint_context=('has_joint_context', 'sum')).reset_index()
    model_features = feature_rows()
    bundle = joblib.load(FORECAST / 'additive_50_2025.joblib')
    sample = pd.read_parquet(FORECAST / 'verification/inference_example_2025.parquet')
    replay = blend.predict(bundle, sample)
    expected = pd.read_parquet(FORECAST / 'verification/inference_expected_2025.parquet')
    pd.testing.assert_frame_equal(replay, expected, check_exact=False, rtol=1e-12, atol=1e-12)
    probe, probe_rows = forecast_input_audit(lambda frame: blend.predict(bundle, frame), sample)
    assert probe['max_output_difference_ug_m3'] == 0
    assert probe['extra_columns_leave_baseline_unchanged']
    assert probe['positive_control_max_difference_ug_m3'] > 0
    forecasts = pd.read_parquet(FORECAST / 'additive_50_2025.parquet',
                               columns=['sgg_code', 'date', 'prediction', 'pm25'])
    valid = forecasts.pm25.notna()
    error = forecasts.loc[valid, 'prediction'] - forecasts.loc[valid, 'pm25']
    curve, curve_rows, curve_example = curve_replay()
    emissions = emissions_replay(inputs)
    summary = dict(
        schema_version=1, observations=dict(rows=len(pm), valid_days=int(annual.pm_valid_days.sum()),
            start=str(pm.date.min().date()), end=str(pm.date.max().date()), regions=len(inputs.codes)),
        weather=dict(rows=len(met), complete_days=int(annual.weather_valid_days.sum())),
        capss=dict(rows=len(inputs.capss), unallocated_rows=len(excluded),
            years=sorted(map(int, inputs.capss.year.unique())),
            pollutant_columns=list(POLLUTANTS.values()),
            scope='Reported sectors only; missing sectors/years are not zero or carried forward'),
        annual_context=dict(rows=len(annual), joint_region_years=int(annual.has_joint_context.sum()),
            note='Retrospective context only; coverage is not causal identification'),
        forecast=dict(required_raw_columns=ca.BASE_COLS, feature_audit_models=int(model_features.model.nunique()),
            capss_mass_features=int(model_features.is_capss_mass.sum()),
            direct_era5_in_selected_raw_features=sorted(set(ca.BASE_COLS) & set(WEATHER_COLUMNS)),
            saved_replay_rows=len(replay), input_probe=probe,
            reused_2025_diagnostic=dict(rows=len(forecasts), observed_rows=int(valid.sum()),
                mae_ug_m3=float(error.abs().mean()), rmse_ug_m3=float(np.sqrt((error**2).mean())))),
        response_curve=curve, external_response_import='implemented; matching request and model evidence still required',
        general_policy_delta_available=False, policy_effect_validated=False,
        gaps=['General regional/species/time-resolved emissions-to-concentration response is absent.',
              'Annual CAPSS is not daily intervention history; joined observations do not identify a causal response.',
              'A full-year response requires a matching model experiment or a separately validated estimator.'],
        existing_paths=['Weather OLS and historical forecast models have no CAPSS mass inputs.',
            'Latest cutoff model uses observed state and CAMS; direct ERA5 columns are absent.',
            'Distance/wind exposure is an index; manual sensitivity coefficients are unvalidated assumptions.',
            'Legacy mock concentration betas are demonstration values, not estimated policy responses.'])
    tables = {'annual_context.csv': annual, 'yearly_coverage.csv': yearly,
        'policy_input_coverage.csv': policy_coverage, 'policy_input_summary.csv': policy_summary,
        'unallocated_capss.csv': excluded,
        'reported_sector_emissions.csv': inputs.capss.loc[inputs.capss.sgg_code.isin(inputs.codes),
            ['sgg_code', 'year', 'sector', *POLLUTANTS.values(), 'quality_flag']],
        'model_features.csv': model_features, 'forecast_input_probe.csv': probe_rows,
        'curve_heldout_replay.csv': curve_rows, 'curve_reference10_alternative30.csv': curve_example,
        'emissions_input_probe.csv': emissions}
    for name, table in tables.items():
        table.to_csv(output / name, index=False, encoding='utf-8-sig', lineterminator='\n')
    for path in paths:
        key = str(path.relative_to(ROOT)).replace('\\', '/')
        if sha(path) != stamps[key]:
            raise ValueError(f'Source changed during audit: {key}')
    def write_json(name, value):
        (output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                                   encoding='utf-8', newline='\n')
    write_json('summary.json', summary)
    # Manifest is the completion marker. Partial runs have no manifest.
    write_json('manifest.json', dict(completed_at=datetime.now(timezone.utc).isoformat(),
        input_sha256=stamps, source_files_unchanged=True,
        output_sha256={name: sha(output / name) for name in [*tables, 'summary.json']}))
    print(json.dumps(dict(output=str(output), annual_rows=len(annual),
        joint_region_years=int(annual.has_joint_context.sum()), forecast_probe=probe,
        curve_max_error=curve['max_interpolation_error_ug_m3'], source_files_unchanged=True),
        ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'tmp/concentration-capability' /
                        datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    run(parser.parse_args().output)
