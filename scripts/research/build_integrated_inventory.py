"""Freeze all nine reported CAPSS2023 species; never rewrite older inventories."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import numpy as np
import pandas as pd
from clicomap.pipeline.common import RegionMapper, boundaries
from clicomap.scenarios.emission_inventory import SPECIES
from clicomap.research_validation.industrial_readiness import public_table_rows

VERSION = 'capss2023_joint_reported_subtotals_v1'
WORKBOOK = 'clicomap/data/raw/power_boundary_2026-10-23/capss_2023.xlsx'
WORKBOOK_SHA = 'bdf13aa612b4629b5e5c0f05d9fbc38c2d12ed710ed0e2171fdc967d3b897e24'
REFERENCE = 'clicomap/data/raw/industrial_readiness_2026-09-30/capss_year.html'
REFERENCE_SHA = 'afd25acfee9e80a267f0b590d8bac0dbe26afadb3e6fba8653af8c07484590f0'
RAW_LABELS = {'PM2.5': 'PM-2.5', 'PM10': 'PM-10'}


def canonical(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)+'\n').encode('utf-8')


def aggregate(raw):
    """Reported sums in t/year, retaining every blank/zero cell count."""
    keys = ['source_region', 'sector']
    if raw[keys].isna().any().any():
        raise ValueError('Missing source geography or sector')
    x = raw.copy()
    for species in SPECIES:
        x[species] = pd.to_numeric(x[species], errors='raise')
        known = x[species].dropna()
        if not np.isfinite(known).all() or known.lt(0).any():
            raise ValueError('Invalid reported emission cell')
    g = x.groupby(keys, sort=True)
    out = g[list(SPECIES)].sum(min_count=1).div(1000).rename(columns=SPECIES)
    for species, col in SPECIES.items():
        out[col+'_reported_cells'] = g[species].count()
        out[col+'_blank_cells'] = g.size()-g[species].count()
        out[col+'_zero_cells'] = x.assign(z=x[species].eq(0)).groupby(keys).z.sum()
    out['source_rows'] = g.size()
    return out.reset_index()


def national_checks(frame, document):
    matches = [row for row in public_table_rows(document) if len(row) == 10 and row[0] == '2023']
    if len(matches) != 1:
        raise ValueError('Expected one official2023 national total row')
    order = ['PM2.5', 'SOx', 'NOx', 'VOC', 'NH3', 'CO', 'TSP', 'PM10', 'BC']
    checks = []
    for species, cell in zip(order, matches[0][1:]):
        reference = float(cell.replace(',', ''))
        total = float(frame[SPECIES[species]].sum(min_count=1))
        checks.append(dict(pollutant=species, reported_subtotal_t=total,
            official_rounded_t=reference, difference_t=total-reference,
            matches_published_rounding=abs(total-reference) <= .500001))
    if not all(c['matches_published_rounding'] for c in checks):
        raise ValueError('Nine-species national reconciliation failed: '+str(checks))
    return checks


def build(output):
    for relative, expected in [(WORKBOOK, WORKBOOK_SHA), (REFERENCE, REFERENCE_SHA)]:
        if sha256((ROOT/relative).read_bytes()).hexdigest() != expected:
            raise ValueError('Frozen source changed: '+relative)
    raw = pd.read_excel(ROOT/WORKBOOK, header=3, engine='openpyxl')
    expected = ['Unnamed: '+str(i) for i in range(7)]+['CO', 'NOx', 'SOx', 'TSP', 'PM-10', 'PM-2.5', 'VOC', 'NH3', 'BC']
    if list(raw) != expected:
        raise ValueError('Official2023 detailed schema changed')
    title = pd.read_excel(ROOT/WORKBOOK, header=None, nrows=4, engine='openpyxl')
    if title.iloc[2, 7] != '2023년 배출량 (kg/yr)':
        raise ValueError('Year or mass unit changed')
    raw = raw.rename(columns={'Unnamed: 0': 'sido', 'Unnamed: 1': 'district', 'Unnamed: 2': 'sector',
                              **{v: k for k, v in RAW_LABELS.items()}})
    if raw[['sido', 'district', 'sector']].isna().any().any():
        raise ValueError('Official source identity missing')
    raw['source_region'] = raw.sido+' '+raw.district
    frame = aggregate(raw)
    mapper = RegionMapper(geo=boundaries())
    frame['sgg_code'] = frame.source_region.map(mapper.resolve)
    mapped = frame.loc[frame.sgg_code.notna()]
    if mapped.duplicated(['sgg_code', 'sector']).any():
        raise ValueError('Ambiguous many-to-one geography mapping')
    checks = national_checks(frame, (ROOT/REFERENCE).read_text(encoding='utf-8'))
    rows = json.loads(frame.to_json(orient='records', double_precision=15, force_ascii=False))
    doc = dict(schema=1, version=VERSION, year=2023, unit='t/year',
        scope='reported_detail_subtotals_not_complete_physical_inventory',
        species=dict(SPECIES), source=dict(path=WORKBOOK, sha256=WORKBOOK_SHA,
            url='https://air.go.kr/file/download.do?fileId=887', retrieved_at='2026-10-23T02:32:24.941657+00:00', rows=len(raw)),
        national_source=dict(path=REFERENCE, sha256=REFERENCE_SHA,
            url='https://www.air.go.kr/capss/emission/year.do?menuId=29', retrieved_date='2026-09-30'),
        geography_sha256=sha256((ROOT/'clicomap/data/static/sgg.geojson').read_bytes()).hexdigest(),
        national_checks=checks, rows=rows,
        limitations=['Reported inventory estimates are not measured policy effects.',
            'Blank detail cells remain unknown; subtotal presence does not establish physical completeness.',
            'Unmapped sea emissions are retained and never allocated to a land region.',
            'TSP, PM10, PM2.5 and BC overlap; do not sum species masses into one reduction score.',
            'CO is carbon monoxide, not CO2 or greenhouse gas emissions.'])
    body = canonical(doc)
    manifest = dict(bundle='inventory_2023_9.json', sha256=sha256(body).hexdigest(), bytes=len(body),
        source=doc['source'], national_source=doc['national_source'], rows=len(rows),
        mapped_rows=len(mapped), unmapped_rows=int(frame.sgg_code.isna().sum()),
        source_rows=len(raw), national_checks=checks)
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    for name, payload in [('inventory_2023_9.json', body), ('manifest.json', canonical(manifest))]:
        path = output/name
        if path.exists():
            if path.read_bytes() != payload:
                raise ValueError('Existing frozen output differs: '+str(path))
        else:
            with path.open('xb') as stream:
                stream.write(payload)
    print(json.dumps({k: manifest[k] for k in ('sha256', 'bytes', 'rows', 'mapped_rows', 'unmapped_rows', 'source_rows', 'national_checks')}))


if __name__ == '__main__':
    build(sys.argv[1] if len(sys.argv)>1 else ROOT/'data/integrated_inventory/2026-10-27')
