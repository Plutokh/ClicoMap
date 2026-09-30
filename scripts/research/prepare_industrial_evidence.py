"""Prepare an offline, inspectable industrial-policy evidence pack.

Original sources and production inputs are never overwritten. Outputs require
a new directory under tmp/. No training, emission zero-fill or daily mass proxy.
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

import pandas as pd

from clicomap.pipeline.common import RegionMapper, WEATHER_COLUMNS, boundaries
from clicomap.research_validation.activity import normalize_daily, reconcile_daily
from clicomap.research_validation.industrial_readiness import (
    SPECIES, aggregate_detail, cell_ledger, compare_national, event_bridge,
    industrial_coverage, monthly_bridge, national_reference, public_table_rows)
from clicomap.research_validation.normalize import normalize_source
from clicomap.research_validation.operations import read_operation_source, operating_months, reconcile_annual
from clicomap.research_validation.sources import resolve_source


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def run(output: Path):
    output = output.resolve()
    if not output.is_relative_to((ROOT / 'tmp').resolve()) or output.exists():
        raise ValueError('Choose a NEW output directory under the project tmp/')
    inputs = {}

    def tracked(path, expected=None):
        path = (ROOT / path).resolve()
        if not path.is_relative_to(ROOT):
            raise ValueError('Source must stay in project')
        actual = sha(path)
        if expected and actual != expected:
            raise ValueError(f'Source hash mismatch: {path.name}')
        inputs[str(path.relative_to(ROOT))] = actual
        return path

    own_registry = tracked('data/industrial_readiness/sources.json')
    evidence = json.loads(own_registry.read_text('utf-8'))
    sources = {s['id']: tracked(s['local_path'], s['sha256']) for s in evidence['sources']}
    reference = national_reference(sources['capss_year'].read_text('utf-8'))
    tracked('clicomap/data/static/sgg.geojson')
    geo = boundaries()
    mapper = RegionMapper(geo=geo)
    legacy_path = tracked('clicomap/data/processed/capss_sector_yearly.parquet')
    legacy = pd.read_parquet(legacy_path)
    duplicate_rows = []
    bodies = {}
    for year, part in legacy.groupby('year'):
        if part[['source_file', 'source_sha256']].drop_duplicates().shape[0] != 1:
            raise ValueError('Expected one original workbook per year')
        source_path = tracked(part.source_file.iloc[0], part.source_sha256.iloc[0])
        body = pd.read_excel(source_path, header=2, engine='calamine')
        # Verify region/sector cells, not only a matching nationwide sum.
        source_values = body.rename(columns={'대분류': 'sector', **SPECIES})
        source_values['source_region'] = body['시도'] + ' ' + body['시군구']
        columns = list(SPECIES.values())
        source_values[columns] = source_values[columns].div(1000)
        pd.testing.assert_frame_equal(
            source_values.set_index(['source_region', 'sector'])[columns].sort_index(),
            part.set_index(['source_region', 'sector'])[columns].sort_index(), check_dtype=False)
        bodies[int(year)] = body
        for previous, other in bodies.items():
            if previous < year and body.equals(other):
                duplicate_rows.append(dict(year=int(year), matches_year=previous,
                                           identical_body_rows=len(body), source_file=str(source_path.relative_to(ROOT))))
    legacy_comparison = compare_national(legacy, reference)
    raw = pd.read_excel(sources['capss_2020_official'], header=3, engine='calamine')
    expected = ['Unnamed: '+str(i) for i in range(7)] + ['CO', 'NOx', 'SOx', 'TSP', 'PM-10', 'PM-2.5', 'VOC', 'NH3', 'BC']
    if list(raw.columns) != expected or len(raw) != evidence['capss_2020_rows']:
        raise ValueError('Official 2020 workbook schema or rows changed')
    raw = raw.rename(columns={'Unnamed: 0': '시도', 'Unnamed: 1': '시군구', 'Unnamed: 2': '대분류',
                              'VOC': 'VOCs', 'NH3': 'NH₃'})
    correction = aggregate_detail(raw, 2020)
    correction['sgg_code'] = correction.source_region.map(mapper.resolve)
    correction['source_file'] = str(sources['capss_2020_official'].relative_to(ROOT))
    correction['source_sha256'] = inputs[correction.source_file.iloc[0]]
    correction['review_role'] = 'reported_subtotals_from_official_detail'
    old = legacy[legacy.year.eq(2020)].melt(['source_region', 'sector'],
        value_vars=list(SPECIES.values()), var_name='pollutant_column', value_name='legacy_tpy')
    new = correction.melt(['source_region', 'sector'], value_vars=list(SPECIES.values()),
        var_name='pollutant_column', value_name='corrected_reported_subtotal_tpy')
    correction_diff = old.merge(new, on=['source_region', 'sector', 'pollutant_column'],
                                 how='outer', validate='one_to_one', indicator=True)
    correction_diff['difference_tpy'] = correction_diff.corrected_reported_subtotal_tpy - correction_diff.legacy_tpy
    reviewed = pd.concat([legacy[legacy.year.ne(2020)].assign(review_role='existing_reported_aggregate'),
                          correction], ignore_index=True)
    revised_comparison = compare_national(reviewed, reference)
    if not revised_comparison.matches_published_rounding.all():
        raise ValueError('Reviewed inventory does not match all published annual totals')
    ledger = cell_ledger(reviewed, sorted(geo.sgg_code))
    coverage = industrial_coverage(ledger)
    # Cross-check the 2023 sector blank pattern against the official public table.
    official_sectors = public_table_rows(sources['capss_sector_2023'].read_text('utf-8'))
    sector_rows = []
    for cells in official_sectors:
        if len(cells) != 10 or cells[0] not in set(reviewed.sector):
            continue
        for i, species in enumerate(['PM-2.5', 'SOx', 'NOx', 'VOCs', 'NH₃'], 1):
            values = reviewed.loc[reviewed.year.eq(2023) & reviewed.sector.eq(cells[0]), SPECIES[species]]
            shown = float(cells[i].replace(',', '')) if cells[i] else None
            total = values.sum(min_count=1)
            agrees = bool(pd.isna(total)) if shown is None else abs(total-shown) <= .500001
            sector_rows.append(dict(year=2023, sector=cells[0], pollutant=species,
                official_cell=cells[i], local_reported_cells=int(values.notna().sum()),
                reported_subtotal_t=total, agrees=agrees))
    sector_check = pd.DataFrame(sector_rows)
    if len(sector_check) != 65 or not sector_check.agrees.all():
        raise ValueError('Official 2023 sector/blank comparison failed')

    registry = json.loads(tracked('data/case_validation/registry.json').read_text('utf-8'))
    cache = ROOT / 'clicomap/data/raw/case_validation'
    receipts = []

    def body_for(spec):
        body, receipt = resolve_source(spec, ROOT, cache, offline=True)
        receipts.append(receipt)
        if body is None:
            raise ValueError('Missing reviewed local source: '+spec['id'])
        path = cache / (spec['sha256']+'.blob')
        if not path.exists():
            path = ROOT / spec['local_path']
        tracked(path, spec['sha256'])
        return body

    west_spec = next(s for s in registry['datasets'] if s['id'] == 'west')
    daily_spec = next(s for s in registry['activity_datasets'] if s['id'] == 'west_taean_daily')
    west_body = body_for(west_spec)
    monthly = normalize_source(west_body, west_spec)
    daily = normalize_daily(body_for(daily_spec), daily_spec)
    audit = reconcile_daily(daily, monthly, daily_spec)
    bridge = monthly_bridge(monthly, audit)
    operation_frames = {s['adapter']: read_operation_source(body_for(s), s)
                        for s in registry['operation_datasets'] if s['adapter'] != 'catalog'}
    protocol = json.loads(tracked('data/case_validation/operation_protocol.json').read_text('utf-8'))
    annual = reconcile_annual(operation_frames['performance'], operation_frames['fuel'],
                              operation_frames['utilization'], operating_months(west_body, west_spec), protocol)
    event = evidence['event']
    case = event_bridge(event, daily, bridge)
    observations = pd.read_parquet(tracked('clicomap/data/processed/pm25_sgg_daily.parquet'))
    weather = pd.read_parquet(tracked('clicomap/data/processed/weather_sgg_daily.parquet'))
    # Name-to-boundary mapping is a regional context join, not a stack identifier.
    if mapper.resolve('충청남도 태안군') != event['context_sgg_code']:
        raise ValueError('Event context region mapping changed')
    dates = pd.date_range(pd.Timestamp(event['date'])-pd.Timedelta(days=30),
                          pd.Timestamp(event['date'])+pd.Timedelta(days=30))
    grid = pd.DataFrame({'date': dates, 'sgg_code': event['context_sgg_code']})
    context = grid.merge(observations[['sgg_code', 'date', 'pm25', 'quality_flag']],
                         on=['sgg_code', 'date'], how='left', validate='one_to_one')
    context = context.merge(weather[['sgg_code', 'date', *WEATHER_COLUMNS]],
                            on=['sgg_code', 'date'], how='left', validate='one_to_one')
    context['event_day'] = context.date.eq(pd.Timestamp(event['date']))
    context['causal_effect_estimate'] = False
    for name in ['clicomap/research_validation/industrial_readiness.py',
                 'clicomap/research_validation/activity.py', 'clicomap/research_validation/operations.py',
                 'clicomap/research_validation/normalize.py', 'clicomap/research_validation/sources.py',
                 'clicomap/pipeline/common.py', 'scripts/research/prepare_industrial_evidence.py']:
        tracked(name)
    if any(sha(ROOT / name) != value for name, value in inputs.items()):
        raise ValueError('Input changed during preparation')
    output.mkdir(parents=True)
    tables = dict(capss_original_year_checks=legacy_comparison,
        capss_duplicate_years=pd.DataFrame(duplicate_rows), capss_reviewed_year_checks=revised_comparison,
        capss_2023_sector_checks=sector_check, capss_2020_correction_diff=correction_diff, capss_cell_ledger=ledger,
        capss_industrial_coverage=coverage,
        capss_unallocated=reviewed[reviewed.sgg_code.isna()],
        industrial_monthly_bridge=bridge, industrial_annual_audit=annual,
        policy_event_bridge=case, policy_event_regional_context=context)
    for name, frame in tables.items():
        frame.to_csv(output / (name+'.csv'), index=False, encoding='utf-8-sig')
    reviewed.to_parquet(output / 'capss_reported_sector_yearly.parquet', index=False)
    summary = dict(created_at=datetime.now(timezone.utc).isoformat(),
        output_role='research_evidence_pack_not_production_inventory',
        corrected_year=2020, corrected_detail_rows=len(raw), corrected_sector_rows=len(correction),
        original_failed_years=sorted(legacy_comparison.loc[~legacy_comparison.matches_published_rounding, 'year'].unique().tolist()),
        reviewed_national_checks=len(revised_comparison),
        ledger_cells=len(ledger), cell_status_counts=ledger.cell_status.value_counts().to_dict(),
        daily_month_status_counts=audit.status.value_counts().to_dict(),
        monthly_pollutant_pairs=len(bridge), usable_monthly_pollutant_pairs=int(bridge.paired_month_usable.sum()),
        annual_unit_years=len(annual), usable_annual_unit_years=int(annual.feature_eligible.sum()),
        event_units=len(event['units']), event_unit_pollutant_pairs=len(case),
        event_pairs_with_monthly_mass=int(case.enclosing_month_emissions_t.notna().sum()),
        regional_context_days=len(context), event=event,
        no_zero_imputation=True, policy_effect_validated=False,
        missing_cause_unresolved=True, production_inputs_changed=False)
    (output/'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    outputs = {p.name: sha(p) for p in output.iterdir() if p.is_file()}
    (output/'manifest.json').write_text(json.dumps(dict(inputs=inputs, outputs=outputs,
        source_receipts=receipts, inputs_unchanged=True), ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output)
