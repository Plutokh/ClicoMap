"""Pinned source loading and explicit assumed availability; never invent vintages."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

import numpy as np
import pandas as pd

from clicomap.research_validation.operations import operating_months, UNITS
from clicomap.research_validation.sources import digest, read_registry, resolve_source

ROOT = Path(__file__).resolve().parents[2]
MODELS = ['recent_24', 'recent_3', 'seasonal_3', 'state_tree']


def protocol() -> dict:
    p = json.loads((ROOT/'data/case_validation/forecast_protocol.json').read_bytes())
    expected = dict(schema_version=1, protocol_id='taean-next-month-v1',
        issue_rule='first_day_of_month_Asia_Seoul', horizon_months=1,
        assumed_release_month_offset=4, development_period='2020-01/2023-12',
        diagnostic_period='2024-01/2025-06', warmup_start='2016-01',
        generation_models=MODELS, selection_metric='macro_unit_generation_wape_pct',
        training_window_months=60, minimum_tree_rows=120, minimum_unit_months=12,
        mass_window_months=24, interval_window_months=36, minimum_calibration_months=12,
        interval_target_coverage=.9, pilot_wape_max_pct=25., production_wape_max_pct=20.,
        minimum_mae_improvement_pct=15., maximum_absolute_bias_pct=5.,
        minimum_scored_coverage_pct=90., availability_verified=False,
        independent_validation=False, auto_promote=False)
    if p != expected:
        raise ValueError('Unreviewed forecast protocol')
    return p


def month(value: str) -> pd.Period:
    import re
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', value):
        raise ValueError('Month must be YYYY-MM')
    return pd.Period(value, freq='M')


def prepare(monthly: pd.DataFrame, p: dict) -> pd.DataFrame:
    x = monthly.copy()
    key = ['plant_id', 'unit_id', 'month', 'pollutant']
    if x.empty or x[key].isna().any().any() or x.duplicated(key).any():
        raise ValueError('Empty, missing or duplicate forecast source key')
    if not x.plant_id.eq('taean').all() or not x.unit_id.isin(UNITS.values()).all():
        raise ValueError('Unreviewed forecast plant or unit')
    if not x.pollutant.isin(['NOx', 'SOx']).all():
        raise ValueError('Unreviewed forecast pollutant')
    for name in ['generation_mwh', 'emissions_t', 'capacity_mw']:
        values = x[name].dropna()
        if not np.isfinite(values).all() or values.lt(0).any():
            raise ValueError('Invalid source quantity')
    grouped = x.groupby(['unit_id', 'month'], sort=False)
    if not grouped[['generation_mwh', 'capacity_mw', 'activity_status']].nunique(dropna=False).eq(1).all().all():
        raise ValueError('Pollutant rows disagree on activity')
    x['period_end'] = x.month.map(lambda s: month(s).end_time.date().isoformat())
    x['assumed_available_from'] = x.month.map(lambda s: str(month(s)+p['assumed_release_month_offset']))
    x['published_at'] = None
    x['first_received_at'] = None
    x['availability_basis'] = 'assumed_lag_current_revision'
    x['availability_verified'] = False
    return x


def load_inputs():
    p = protocol()
    registry = read_registry(ROOT/'data/case_validation/registry.json')
    spec = next(s for s in registry['datasets'] if s['id'] == 'west')
    body, receipt = resolve_source(spec, ROOT, ROOT/'clicomap/data/raw/case_validation', offline=True)
    if body is None or receipt['status'] != 'verified_local':
        raise ValueError('Pinned monthly source is unavailable')
    x = prepare(operating_months(body, spec), p)
    receipt.update(snapshot_read_at=datetime.now(timezone.utc).isoformat(),
        actual_period=f'{x.month.min()}/{x.month.max()}', historical_release_verified=False,
        note='Snapshot read time is not a historical publication or first-received time.')
    return x, p, receipt


def available(x: pd.DataFrame, issued_month: str) -> pd.DataFrame:
    month(issued_month)
    return x[x.assumed_available_from.le(issued_month)].copy()


def input_hashes() -> dict:
    paths = [ROOT/'data/case_validation/forecast_protocol.json', ROOT/'data/case_validation/registry.json']
    paths += sorted((ROOT/'clicomap/emissions_forecast').glob('*.py'))
    paths += [ROOT/'clicomap/research_validation'/name for name in ['operations.py', 'normalize.py', 'sources.py']]
    paths += [ROOT/'scripts/research/develop_emission_forecast.py']
    return {v.relative_to(ROOT).as_posix(): digest(v.read_bytes()) for v in paths if v.exists()}
