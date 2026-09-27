"""Explicit provider adapters. Preserve missing/zero/measurement-scope distinctions."""
from __future__ import annotations

from io import BytesIO
import numpy as np
import pandas as pd

from clicomap.pipeline.kospo_audit import normalize as kospo_normalize
from clicomap.pipeline.kospo_additional_audit import revise_fuel_history
from .sources import digest

KEY = ['dataset_id', 'plant_id', 'unit_id', 'month', 'pollutant']
WEST_COLUMNS = ['발전소', '호기', '날짜', '발전용량(MW)', '발전량(MWh)', 'SOx', 'NOx', '먼지(TSP)', '비고']
WEST_PLANTS = {'태안': 'taean', '평택': 'pyeongtaek', '서인천': 'seoincheon',
               '군산': 'gunsan', '김포': 'gimpo'}


def finish(frame: pd.DataFrame, spec: dict, source_hash: str) -> pd.DataFrame:
    x = frame.copy()
    x['dataset_id'] = spec['id']
    x['source_sha256'] = source_hash
    x['resolution'] = 'month'
    x['unit'] = 't/month'
    if x[KEY].isna().any().any() or x.duplicated(KEY).any():
        raise ValueError('Missing or duplicate source observation key')
    if not x.month.str.fullmatch(r'\d{4}-(0[1-9]|1[0-2])').all():
        raise ValueError('Expected YYYY-MM')
    pd.to_datetime(x.month, format='%Y-%m', errors='raise')
    if spec.get('actual_period') and f'{x.month.min()}/{x.month.max()}' != spec['actual_period']:
        raise ValueError('Actual source period differs from the reviewed registry')
    for column in ['emissions_t', 'generation_mwh']:
        values = x[column].dropna()
        if not np.isfinite(values).all() or (values < 0).any():
            raise ValueError('Negative or nonfinite measurement')
    x['benchmark_eligible'] = x.mass_status.eq('reported_positive') & x.pollutant.isin(['NOx', 'SOx'])
    # No policy dates, physical stack mapping, or instrument status are inferred from zeros.
    x['physical_mapping_verified'] = False
    return x.sort_values(KEY).reset_index(drop=True)


def normalize_source(body: bytes, spec: dict) -> pd.DataFrame:
    source_hash = digest(body)
    if source_hash != spec['sha256']:
        raise ValueError('Unreviewed source version')
    units = {'kospo_monthly_kg': 'kg/month', 'west_monthly_t': 't/month'}
    if spec['adapter'] not in units:
        raise ValueError('Unsupported adapter; unknown units cannot be scored as tonnes')
    if spec.get('unit') != units[spec['adapter']]:
        raise ValueError('Registry mass unit does not match the reviewed provider adapter')
    raw = pd.read_csv(BytesIO(body), encoding=spec['encoding'], dtype=str)
    if len(raw) != spec['expected_rows']:
        raise ValueError('Source row count changed')
    if spec['adapter'] == 'kospo_monthly_kg':
        x = revise_fuel_history(kospo_normalize(raw, source_hash)).rename(columns={
            'unit_label': 'unit_id', 'value_status': 'mass_status'})
        x['emissions_t'] = x.reported_value_kg / 1000
        x['generation_mwh'] = np.nan
        x['activity_status'] = 'not_available_at_reported_unit_scope'
        x['source_note'] = ''
        keep = ['plant_id', 'plant_name', 'unit_id', 'month', 'pollutant', 'emissions_t',
                'generation_mwh', 'mass_status', 'activity_status', 'source_row', 'source_note']
        return finish(x[keep], spec, source_hash)
    if spec['adapter'] != 'west_monthly_t':
        raise ValueError('Unsupported adapter; unknown units cannot be scored as tonnes')
    if list(raw.columns) != WEST_COLUMNS or not raw['발전소'].isin(WEST_PLANTS).all():
        raise ValueError('Unexpected Western Power source schema or plant')
    raw['source_row'] = np.arange(2, len(raw) + 2)
    x = raw.rename(columns={'발전소': 'plant_name', '호기': 'unit_id', '날짜': 'month',
                            '발전량(MWh)': 'generation_mwh', '비고': 'source_note'})
    x['plant_id'] = x.plant_name.map(WEST_PLANTS)
    x['generation_mwh'] = pd.to_numeric(x.generation_mwh, errors='raise')
    capacity = pd.to_numeric(x['발전용량(MW)'], errors='raise')
    if capacity.isna().any() or not np.isfinite(capacity).all() or capacity.lt(0).any():
        raise ValueError('Invalid generation capacity')
    days = pd.to_datetime(x.month, format='%Y-%m', errors='raise').dt.days_in_month
    x['activity_status'] = np.select([
        x.generation_mwh.isna(), x.generation_mwh.gt(capacity * days * 24), x.generation_mwh.eq(0)
    ], ['missing', 'above_calendar_capacity', 'reported_zero'], default='reported_positive')
    rows = []
    for field, species in [('NOx', 'NOx'), ('SOx', 'SOx'), ('먼지(TSP)', 'total_dust')]:
        part = x[['plant_id', 'plant_name', 'unit_id', 'month', 'generation_mwh',
                  'activity_status', 'source_row', 'source_note']].copy()
        part['pollutant'] = species
        part['emissions_t'] = pd.to_numeric(x[field], errors='raise')
        part['mass_status'] = np.select([part.emissions_t.isna(), part.emissions_t.eq(0)],
            ['missing_source_cell', 'zero_cause_unconfirmed'], default='reported_positive')
        rows.append(part)
    return finish(pd.concat(rows, ignore_index=True), spec, source_hash)


def coverage_table(panel: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for key, x in panel.groupby(['dataset_id', 'plant_id', 'unit_id', 'pollutant'], sort=True):
        expected = pd.period_range(x.month.min(), x.month.max(), freq='M')
        rows.append(dict(zip(['dataset_id', 'plant_id', 'unit_id', 'pollutant'], key),
            first_month=x.month.min(), last_month=x.month.max(), rows=len(x),
            missing_month_rows=len(expected) - x.month.nunique(),
            usable_positive_months=int(x.benchmark_eligible.sum()),
            unresolved_zero_months=int(x.mass_status.eq('zero_cause_unconfirmed').sum()),
            missing_mass_months=int(x.emissions_t.isna().sum()),
            matched_activity_months=int((x.benchmark_eligible & x.activity_status.eq('reported_positive')).sum())))
    return pd.DataFrame(rows)
