"""Conservative source audit. Reported unit labels are not physical generator IDs."""
from __future__ import annotations

import hashlib
import numpy as np
import pandas as pd

COLUMNS = ['사업장명', '호기', '년월', '황산화물 배출량', '질소산화물 배출량', '총먼지 배출량']
POLLUTANTS = {'황산화물 배출량': 'SOx', '질소산화물 배출량': 'NOx', '총먼지 배출량': 'total_dust'}
PLANTS = {
    '한국남부발전㈜하동빛드림본부': ('hadong', 'coal'),
    '한국남부발전㈜삼척빛드림본부': ('samcheok', 'coal'),
    '한국남부발전㈜남제주빛드림본부(기력)': ('namjeju_thermal', 'oil_bio_history_unresolved'),
    '한국남부발전㈜남제주빛드림본부(복합)': ('namjeju_cc', 'LNG_combined'),
    '한국남부발전㈜남제주발전본부한림발전소': ('hallim', 'LNG_combined'),
    '한국남부발전㈜신인천빛드림본부': ('sinincheon', 'LNG_combined'),
    '한국남부발전㈜부산빛드림본부': ('busan', 'LNG_combined'),
    '한국남부발전㈜영월빛드림본부': ('yeongwol', 'LNG_combined'),
    '한국남부발전㈜안동빛드림본부': ('andong', 'LNG_combined'),
    '한국남부발전㈜신세종빛드림본부': ('sinsejong', 'LNG_combined'),
}


def normalize(raw: pd.DataFrame, source_sha256: str) -> pd.DataFrame:
    if list(raw.columns) != COLUMNS:
        raise ValueError('Unexpected source schema')
    if raw.isna().any().any():
        raise ValueError('Missing source cell; audit before normalization')
    x = raw.copy()
    x['호기'] = x['호기'].astype(str)
    if not x['호기'].str.fullmatch(r'[0-9]+[A-Z]?').all():
        raise ValueError('Unexpected reported unit label')
    if x.duplicated(COLUMNS[:3]).any():
        raise ValueError('Duplicate plant-unit-month')
    if not x['년월'].astype(str).str.fullmatch(r'\d{4}-\d{2}').all():
        raise ValueError('Expected YYYY-MM month')
    pd.to_datetime(x['년월'], format='%Y-%m', errors='raise')
    if not x['사업장명'].isin(PLANTS).all():
        raise ValueError('Unknown plant: fuel/measurement scope needs review')
    for column in POLLUTANTS:
        x[column] = pd.to_numeric(x[column], errors='raise')
        if (~np.isfinite(x[column]) | (x[column] < 0)).any():
            raise ValueError('Nonfinite or negative emissions')
    x['source_row'] = np.arange(2, len(x) + 2)  # CSV header is line 1
    x['plant_id'] = x['사업장명'].map(lambda p: PLANTS[p][0])
    x['fuel_scope'] = x['사업장명'].map(lambda p: PLANTS[p][1])
    x['reported_unit_key'] = 'kospo:' + x.plant_id + ':' + x['호기']
    z = x.melt(id_vars=[*COLUMNS[:3], 'source_row', 'plant_id', 'fuel_scope', 'reported_unit_key'],
               value_vars=list(POLLUTANTS), var_name='pollutant_source_label', value_name='reported_value_kg')
    z = z.rename(columns={'사업장명': 'plant_name', '호기': 'unit_label', '년월': 'month'})
    z['pollutant'] = z.pollutant_source_label.map(POLLUTANTS)
    z['unit'] = 'kg/month'
    lng_scope = z.fuel_scope.eq('LNG_combined') & z.pollutant.isin(['SOx', 'total_dust'])
    z['value_status'] = np.select(
        [lng_scope & z.reported_value_kg.eq(0), lng_scope & z.reported_value_kg.gt(0), z.reported_value_kg.eq(0)],
        ['unmeasured_by_published_scope', 'positive_conflicts_with_published_scope', 'zero_cause_unconfirmed'],
        default='reported_positive')
    # Never turn an unmeasured zero into measured zero, or manufacture outage dates.
    z['reviewed_value_kg'] = z.reported_value_kg.where(z.value_status.eq('reported_positive'))
    z['physical_unit_id'] = pd.NA
    z['policy_effect_eligible'] = False
    z['source_sha256'] = source_sha256
    return z.sort_values(['plant_id', 'unit_label', 'month', 'pollutant']).reset_index(drop=True)


def unit_coverage(long: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows, gaps = [], []
    units = long.drop_duplicates(['reported_unit_key', 'month'])
    for key, x in units.groupby('reported_unit_key', sort=True):
        months = pd.PeriodIndex(x.month, freq='M')
        expected = pd.period_range(months.min(), months.max(), freq='M')
        missing = expected.difference(months)
        first = x.iloc[0]
        rows.append(dict(reported_unit_key=key, plant_id=first.plant_id, plant_name=first.plant_name,
                         unit_label=first.unit_label, first_month=str(months.min()), last_month=str(months.max()),
                         observed_months=len(months), within_span_months=len(expected), missing_months=len(missing),
                         coverage_within_observed_span=len(months)/len(expected), physical_mapping_verified=False))
        gaps.extend(dict(reported_unit_key=key, plant_id=first.plant_id, unit_label=first.unit_label,
                         month=str(m), status='missing_row_within_observed_span') for m in missing)
    return pd.DataFrame(rows), pd.DataFrame(gaps, columns=['reported_unit_key', 'plant_id', 'unit_label', 'month', 'status'])


def annual_reported(long: pd.DataFrame) -> pd.DataFrame:
    x = long.assign(year=long.month.str[:4])
    g = x.groupby(['reported_unit_key', 'plant_id', 'unit_label', 'pollutant', 'year'], sort=True)
    y = g.agg(reported_sum_kg=('reported_value_kg', 'sum'), reported_months=('month', 'nunique'),
              resolved_positive_months=('reviewed_value_kg', 'count')).reset_index()
    sums = g.reviewed_value_kg.sum(min_count=1).reset_index(name='positive_only_subtotal_kg')
    y = y.merge(sums, on=['reported_unit_key', 'plant_id', 'unit_label', 'pollutant', 'year'], validate='1:1')
    y['complete_resolved_year'] = y.reported_months.eq(12) & y.resolved_positive_months.eq(12)
    y['complete_reviewed_sum_kg'] = y.positive_only_subtotal_kg.where(y.complete_resolved_year)
    y['policy_effect_eligible'] = False
    return y


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
