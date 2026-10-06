"""Source-preserving CAPSS review and industrial policy evidence joins.

Reported subtotals are not complete physical inventories. Neither a blank nor
a reported zero proves non-emission, and daily generation is not daily mass.
"""
from __future__ import annotations

from html import unescape
import re

import numpy as np
import pandas as pd

SPECIES = {'NOx': 'nox_tpy', 'SOx': 'sox_tpy', 'PM-2.5': 'pm25_tpy',
           'VOCs': 'voc_tpy', 'NH₃': 'nh3_tpy'}
INDUSTRY = ('에너지산업 연소', '제조업 연소', '생산공정')
KEY = ['source_region', 'year', 'sector']


def public_table_rows(document: str) -> list[list[str]]:
    """Keep empty HTML table cells; no external parser or network required."""
    return [[unescape(re.sub('<[^>]+>', '', c)).strip() for c in
             re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', row, re.S)]
            for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', document, re.S)]


def national_reference(document: str) -> pd.DataFrame:
    rows = []
    for cells in public_table_rows(document):
        if len(cells) == 10 and re.fullmatch(r'20\d{2}', cells[0]):
            for i, pollutant in enumerate(['PM-2.5', 'SOx', 'NOx', 'VOCs', 'NH₃'], 1):
                rows.append(dict(year=int(cells[0]), pollutant=pollutant,
                                 official_rounded_t=float(cells[i].replace(',', '')) if cells[i] else np.nan))
    out = pd.DataFrame(rows)
    if out.empty or out.duplicated(['year', 'pollutant']).any():
        raise ValueError('Missing or duplicate official annual totals')
    return out


def aggregate_detail(raw: pd.DataFrame, year: int) -> pd.DataFrame:
    """Official detailed workbook -> reported region/sector subtotals in tonnes.

    Retain missing-cell counts: a subtotal with blanks is not a complete total.
    Columns must already be explicitly renamed by the reviewed adapter.
    """
    keys = ['시도', '시군구', '대분류']
    if raw[keys].isna().any().any():
        raise ValueError('Missing detailed CAPSS identity')
    x = raw.copy()
    x['source_region'] = x['시도'] + ' ' + x['시군구']
    x['year'], x['sector'] = year, x['대분류']
    for src in SPECIES:
        x[src] = pd.to_numeric(x[src], errors='raise')
        v = x[src].dropna()
        if not np.isfinite(v).all() or v.lt(0).any():
            raise ValueError('Invalid detailed emissions')
    g = x.groupby(KEY, sort=True)
    out = g[list(SPECIES)].sum(min_count=1).div(1000).rename(columns=SPECIES)
    for src, dst in SPECIES.items():
        out[dst + '_reported_cells'] = g[src].count()
        out[dst + '_blank_cells'] = g.size() - g[src].count()
        out[dst + '_zero_cells'] = x.assign(z=x[src].eq(0)).groupby(KEY).z.sum()
    out['source_rows'] = g.size()
    return out.reset_index()


def compare_national(frame: pd.DataFrame, reference: pd.DataFrame) -> pd.DataFrame:
    """Test displayed whole-tonne totals including the unallocated sea inventory."""
    totals = frame.groupby('year')[list(SPECIES.values())].sum(min_count=1)
    totals = totals.rename(columns={v: k for k, v in SPECIES.items()}).reset_index()
    totals = totals.melt('year', var_name='pollutant', value_name='reported_subtotal_t')
    out = totals.merge(reference, on=['year', 'pollutant'], how='left', validate='one_to_one')
    out['difference_t'] = out.reported_subtotal_t - out.official_rounded_t
    out['matches_published_rounding'] = out.difference_t.abs().le(.500001)
    return out


def cell_ledger(frame: pd.DataFrame, regions: list[str]) -> pd.DataFrame:
    """Explicit expected grid, distinguishing absent rows from blank cells.

    'National blank' describes the table, never an inferred physical zero.
    The sea row participates in national checks but is not allocated to land.
    """
    if frame[KEY].isna().any().any() or frame.duplicated(KEY).any():
        raise ValueError('Duplicate CAPSS source key')
    for column in SPECIES.values():
        values = frame[column].dropna()
        if not np.isfinite(values).all() or values.lt(0).any():
            raise ValueError('Invalid CAPSS emission value')
    years, sectors = sorted(frame.year.unique()), sorted(frame.sector.unique())
    mapped = frame[frame.sgg_code.notna()].copy()
    if mapped.duplicated(['sgg_code', 'year', 'sector']).any():
        raise ValueError('Ambiguous region mapping')
    if not set(mapped.sgg_code) <= set(regions):
        raise ValueError('CAPSS region outside boundary')
    grid = pd.MultiIndex.from_product([regions, years, sectors],
                                     names=['sgg_code', 'year', 'sector']).to_frame(index=False)
    x = grid.merge(mapped, on=['sgg_code', 'year', 'sector'], how='left',
                   validate='one_to_one', indicator=True)
    results = []
    for src, col in SPECIES.items():
        y = x[['sgg_code', 'year', 'sector', 'source_region', 'source_file', 'source_sha256']].copy()
        y['pollutant'], y['reported_value_tpy'] = src, x[col]
        national = frame.groupby(['year', 'sector'])[col].count()
        national_present = pd.MultiIndex.from_frame(x[['year', 'sector']]).map(national).to_numpy() > 0
        present = x._merge.eq('both')
        y['cell_status'] = np.select(
            [~present, x[col].eq(0), x[col].notna(), ~national_present],
            ['sector_row_absent', 'reported_zero_cause_unconfirmed', 'reported_value',
             'blank_national_sector'], default='blank_local_cell')
        for suffix in ['reported_cells', 'blank_cells', 'zero_cells']:
            detail_col = col + '_' + suffix
            y['detail_' + suffix] = x[detail_col] if detail_col in x else np.nan
        y['physical_zero_confirmed'] = False
        y['missing_cause_confirmed'] = False
        results.append(y)
    return pd.concat(results, ignore_index=True)


def industrial_coverage(ledger: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for key, x in ledger[ledger.sector.isin(INDUSTRY)].groupby(['sgg_code', 'year', 'pollutant']):
        numeric = x.cell_status.eq('reported_value')
        unresolved_detail = x.detail_blank_cells.fillna(0).gt(0)
        rows.append(dict(zip(['sgg_code', 'year', 'pollutant'], key),
            expected_sectors=len(INDUSTRY), reported_sectors=int(numeric.sum()),
            absent_sectors=int(x.cell_status.eq('sector_row_absent').sum()),
            blank_sectors=int(x.cell_status.str.startswith('blank_').sum()),
            reported_subtotal_tpy=x.reported_value_tpy.sum(min_count=1),
            all_sector_values_reported=bool(len(x) == len(INDUSTRY) and numeric.all()),
            detail_has_unresolved_blanks=bool(unresolved_detail.any()),
            physical_inventory_complete=False))
    return pd.DataFrame(rows)


def monthly_bridge(monthly: pd.DataFrame, audit: pd.DataFrame) -> pd.DataFrame:
    keys = ['plant_id', 'unit_id', 'month']
    if audit.duplicated(keys).any():
        raise ValueError('Duplicate activity reconciliation key')
    grid = audit.merge(pd.DataFrame({'pollutant': ['NOx', 'SOx']}), how='cross')
    m = monthly[monthly.dataset_id.eq('west') & monthly.plant_id.eq('taean')
                & monthly.pollutant.isin(['NOx', 'SOx'])]
    cols = keys + ['pollutant', 'emissions_t', 'mass_status', 'activity_status', 'source_row', 'source_sha256']
    out = grid.merge(m[cols], on=keys+['pollutant'], how='left', validate='one_to_one')
    out['mass_status'] = out.mass_status.fillna('monthly_row_absent')
    out['paired_month_usable'] = (out.status.isin(['matched_within_rounding', 'compatible_reported_precision'])
                                 & out.mass_status.eq('reported_positive')
                                 & out.activity_status.eq('reported_positive'))
    out['policy_effect_validated'] = False
    return out


def event_bridge(event: dict, daily: pd.DataFrame, monthly: pd.DataFrame) -> pd.DataFrame:
    """Join a published order to daily activity and the enclosing monthly mass.

    The order's cap and the daily mean cannot establish hourly compliance.
    Monthly emissions are deliberately not allocated to the event day.
    """
    date = pd.Timestamp(event['date'])
    if date.tz is not None or date != date.normalize():
        raise ValueError('Event date must be a local calendar day')
    if not 0 < event['planned_cap_fraction'] <= 1:
        raise ValueError('Invalid planned output cap')
    keys = ['plant_id', 'unit_id', 'date']
    if daily.duplicated(keys).any():
        raise ValueError('Duplicate daily activity key')
    rows = pd.DataFrame({'unit_id': event['units']})
    if rows.unit_id.duplicated().any() or rows.empty:
        raise ValueError('Empty or duplicate event unit')
    rows['plant_id'], rows['date'] = event['plant_id'], date
    out = rows.merge(daily, on=keys, how='left', validate='one_to_one')
    out['month'] = date.strftime('%Y-%m')
    out = out.merge(pd.DataFrame({'pollutant': ['NOx', 'SOx']}), how='cross')
    cols = ['plant_id', 'unit_id', 'month', 'pollutant', 'emissions_t', 'mass_status',
            'source_row', 'source_sha256', 'paired_month_usable', 'status']
    out = out.merge(monthly[cols], on=['plant_id', 'unit_id', 'month', 'pollutant'],
                    how='left', validate='one_to_one', suffixes=('_daily', '_monthly'))
    out = out.rename(columns={'emissions_t': 'enclosing_month_emissions_t',
                              'status': 'month_reconciliation_status'})
    out['daily_mean_load_fraction'] = out.generation_mwh / (out.capacity_mw * 24)
    out['event_id'], out['planned_cap_fraction'] = event['id'], event['planned_cap_fraction']
    out['order_source_url'], out['order_sha256'] = event['source_url'], event['source_sha256']
    out['hourly_compliance_verified'] = False
    out['policy_effect_validated'] = False
    out['daily_emissions_t'] = np.nan
    out['policy_delta_t'] = np.nan
    return out
