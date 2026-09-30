import numpy as np
import pandas as pd
import pytest

from clicomap.research_validation.industrial_readiness import (
    SPECIES, aggregate_detail, cell_ledger, compare_national, event_bridge,
    industrial_coverage, monthly_bridge, national_reference)


def capss():
    rows = []
    for region, sector, value in [('11110', '에너지산업 연소', 2.),
                                  ('11110', '제조업 연소', 0.),
                                  ('11140', '생산공정', 3.),
                                  ('11110', '유기용제 사용', np.nan)]:
        rows.append(dict(sgg_code=region, source_region=region, year=2023, sector=sector,
                         source_file='source.xlsx', source_sha256='abc',
                         **{c: value for c in SPECIES.values()}))
    rows[0]['sox_tpy'] = np.nan
    return pd.DataFrame(rows)


def test_ledger_distinguishes_absent_blank_zero_and_local_gap_without_imputing():
    x = capss()
    original = x.copy(deep=True)
    ledger = cell_ledger(x, ['11110', '11140'])
    y = ledger.set_index(['sgg_code', 'sector', 'pollutant'])
    assert len(ledger) == 2*4*5
    assert y.loc[('11110', '생산공정', 'NOx')].cell_status == 'sector_row_absent'
    assert y.loc[('11110', '유기용제 사용', 'NOx')].cell_status == 'blank_national_sector'
    assert y.loc[('11110', '제조업 연소', 'NOx')].cell_status == 'reported_zero_cause_unconfirmed'
    # Add a national value in the same sector to distinguish the local blank.
    extra = x.iloc[[0]].assign(sgg_code='11140', source_region='11140', sox_tpy=1.)
    z = cell_ledger(pd.concat([x, extra]), ['11110', '11140'])
    row = z[(z.sgg_code=='11110') & (z.sector=='에너지산업 연소') & (z.pollutant=='SOx')].iloc[0]
    assert row.cell_status == 'blank_local_cell' and pd.isna(row.reported_value_tpy)
    assert not ledger.physical_zero_confirmed.any()
    pd.testing.assert_frame_equal(x, original)


def test_missing_industrial_sector_is_not_complete():
    y = industrial_coverage(cell_ledger(capss(), ['11110', '11140']))
    assert not y.all_sector_values_reported.any()
    row = y[(y.sgg_code=='11110') & (y.pollutant=='NOx')].iloc[0]
    assert row.absent_sectors == 1 and row.reported_subtotal_tpy == 2
    assert not row.physical_inventory_complete


def test_duplicate_source_or_boundary_mapping_rejected():
    x = capss()
    with pytest.raises(ValueError, match='Duplicate'):
        cell_ledger(pd.concat([x, x.iloc[[0]]]), ['11110', '11140'])
    with pytest.raises(ValueError, match='Ambiguous'):
        cell_ledger(pd.concat([x, x.iloc[[0]].assign(source_region='alias')]), ['11110', '11140'])
    x.loc[0, 'nox_tpy'] = np.inf
    with pytest.raises(ValueError, match='Invalid'):
        cell_ledger(x, ['11110', '11140'])


def test_detail_preserves_blank_counts_all_missing_and_numeric_zero():
    raw = pd.DataFrame({'시도': ['A']*3, '시군구': ['B']*3, '대분류': ['C']*3,
                        **{s: [1000., np.nan, 0.] for s in SPECIES}})
    raw['SOx'] = np.nan
    x = aggregate_detail(raw, 2020).iloc[0]
    assert x.nox_tpy == 1 and pd.isna(x.sox_tpy)
    assert x.nox_tpy_blank_cells == 1 and x.nox_tpy_zero_cells == 1
    assert x.sox_tpy_blank_cells == 3 and x.source_rows == 3
    raw.loc[0, 'NOx'] = -1
    with pytest.raises(ValueError, match='Invalid'):
        aggregate_detail(raw, 2020)


def test_national_rounding_does_not_accept_wrong_year_or_partial_sea_total():
    cells = ['2020', '100', '100', '100', '100', '100', '0', '0', '0', '0']
    html = '<tr>'+''.join('<td>'+s+'</td>' for s in cells)+'</tr>'
    refs = national_reference(html)
    x = pd.DataFrame([dict(year=2020, **{c: 99.6 for c in SPECIES.values()})])
    assert compare_national(x, refs).matches_published_rounding.all()
    x['nox_tpy'] = 101
    assert not compare_national(x, refs).matches_published_rounding.all()
    with pytest.raises(ValueError, match='duplicate'):
        national_reference(html+html)


def bridge_inputs():
    monthly = pd.DataFrame([dict(dataset_id='west', plant_id='taean', unit_id='1호기',
        month='2019-12', pollutant=p, emissions_t=12., mass_status='reported_positive',
        activity_status='reported_positive', source_row=2, source_sha256='monthly') for p in ['NOx', 'SOx']])
    audit = pd.DataFrame([dict(plant_id='taean', unit_id='1호기', month='2019-12',
                               status='incomplete_daily_month')])
    return monthly, audit


def test_incomplete_daily_month_excluded_and_missing_mass_retained():
    monthly, audit = bridge_inputs()
    out = monthly_bridge(monthly.iloc[:1], audit)
    assert len(out) == 2 and not out.paired_month_usable.any()
    sox = out[out.pollutant=='SOx'].iloc[0]
    assert sox.mass_status == 'monthly_row_absent' and pd.isna(sox.emissions_t)
    audit['status'] = 'compatible_reported_precision'
    out = monthly_bridge(monthly, audit)
    assert out.paired_month_usable.all() and not out.policy_effect_validated.any()
    monthly.loc[0, 'mass_status'] = 'zero_cause_unconfirmed'
    assert monthly_bridge(monthly, audit).paired_month_usable.sum() == 1


def test_event_keeps_missing_unit_and_never_spreads_monthly_mass_to_day():
    monthly, audit = bridge_inputs()
    daily = pd.DataFrame([dict(plant_id='taean', unit_id='1호기', date=pd.Timestamp('2019-12-11'),
        month='2019-12', generation_mwh=600., capacity_mw=100., source_row=2, source_sha256='daily')])
    event = dict(id='case', date='2019-12-11', plant_id='taean', units=['1호기', '2호기'],
                 planned_cap_fraction=.8, source_url='https://example.com', source_sha256='order')
    out = event_bridge(event, daily, monthly_bridge(monthly, audit))
    assert len(out) == 4
    assert out[out.unit_id=='2호기'].generation_mwh.isna().all()
    assert out[out.unit_id=='1호기'].enclosing_month_emissions_t.eq(12).all()
    assert out.daily_emissions_t.isna().all() and out.policy_delta_t.isna().all()
    assert not out.hourly_compliance_verified.any()
    assert not out.policy_effect_validated.any()
    with pytest.raises(ValueError, match='Duplicate'):
        event_bridge(event, pd.concat([daily, daily]), monthly_bridge(monthly, audit))
