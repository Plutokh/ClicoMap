"""Admit only the reviewed2020 official detailed inventory, without overwrites."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import pandas as pd
from clicomap.pipeline.common import RegionMapper,boundaries
from clicomap.research_validation.industrial_readiness import SPECIES,aggregate_detail,compare_national,national_reference
from clicomap.data_access.capss_inventory import VERSION,ROW_COLUMNS,COUNTS,canonical_bytes


def build(output):
    registry=json.loads((ROOT/'data/industrial_readiness/sources.json').read_text('utf-8'))
    sources={s['id']:s for s in registry['sources']}
    receipts={}
    for name in ('capss_2020_official','capss_year'):
        item=sources[name];payload=(ROOT/item['local_path']).read_bytes()
        if sha256(payload).hexdigest()!=item['sha256']:raise ValueError('Frozen source changed: '+name)
        receipts[name]=item
    source=sources['capss_2020_official']
    raw=pd.read_excel(ROOT/source['local_path'],header=3,engine='calamine')
    expected=['Unnamed: '+str(i) for i in range(7)]+['CO','NOx','SOx','TSP','PM-10','PM-2.5','VOC','NH3','BC']
    if list(raw)!=expected or len(raw)!=47152:raise ValueError('Official2020 schema/rows changed')
    raw=raw.rename(columns={'Unnamed: 0':'시도','Unnamed: 1':'시군구','Unnamed: 2':'대분류','VOC':'VOCs','NH3':'NH₃'})
    frame=aggregate_detail(raw,2020)
    frame['sgg_code']=frame.source_region.map(RegionMapper(geo=boundaries()).resolve)
    checks=compare_national(frame,national_reference((ROOT/sources['capss_year']['local_path']).read_text('utf-8')))
    if len(checks)!=5 or not checks.matches_published_rounding.all():raise ValueError('National reconciliation failed')
    rows=[]
    for record in frame.sort_values(['source_region','sector']).to_dict('records'):
        rows.append({col:None if pd.isna(record[col]) else
            int(record[col]) if col in (*COUNTS,'year','source_rows') else record[col] for col in ROW_COLUMNS})
    doc=dict(version=VERSION,year=2020,unit='t/year',
        scope='official_reported_detail_subtotals_not_complete_physical_inventory',
        source=dict(path=source['local_path'],url=source['source_url'],sha256=source['sha256'],retrieved_date=source['retrieved_date'],rows=47152),
        geography_sha256=sha256((ROOT/'clicomap/data/static/sgg.geojson').read_bytes()).hexdigest(),
        national_checks=checks.to_dict('records'),rows=rows,
        limitations=['Blank detail cells are not confirmed physical zero.','Unmapped sea row is retained, never assigned to land.',
                    'Annual inventory estimates are not measured policy effects.','Other years are not revised by this bundle.'])
    payload=canonical_bytes(doc)
    manifest=canonical_bytes(dict(bundle='inventory_2020.json',sha256=sha256(payload).hexdigest(),bytes=len(payload),
        source_receipts=receipts,rows=len(rows),mapped_rows=int(frame.sgg_code.notna().sum()),
        unmapped_rows=int(frame.sgg_code.isna().sum()),national_checks=checks.to_dict('records')))
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    for name,body in [('inventory_2020.json',payload),('manifest.json',manifest)]:
        path=output/name
        if path.exists():
            if path.read_bytes()!=body:raise ValueError('Frozen output differs: '+name)
        else:
            with path.open('xb') as stream:stream.write(body)
    print(json.dumps(dict(sha256=sha256(payload).hexdigest(),bytes=len(payload),rows=len(rows),national_checks_passed=5)))


if __name__=='__main__':build(sys.argv[1] if len(sys.argv)>1 else ROOT/'data/capss_inventory/2026-10-27')
