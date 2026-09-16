"""Audit the fixed KOSPO snapshot and captured official evidence, without model changes."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
import re
import pandas as pd
from clicomap.pipeline.kospo_audit import normalize, unit_coverage, annual_reported, sha256

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT/'clicomap/data/raw/public_collection_2026-09-09/industry/kospo_emissions_2010_2025.csv'
EVIDENCE = ROOT/'clicomap/data/raw/policy_evidence_v1/kospo'
OUT = ROOT/'clicomap/data/processed/policy_evidence_v1/kospo'
EXPECTED_HASH = '8f43fa3b2144d39bb022030d0b768733ea8901275ed9558aa9834c0de854ef8d'


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')


def extract_api_schema(name):
    html = (EVIDENCE/(name+'.html')).read_text(encoding='utf-8')
    match = re.search(r'const swaggerJson = `(.*?)`;', html, re.S)
    if not match:
        raise ValueError(f'Swagger missing: {name}')
    schema = json.loads(match.group(1))
    write_json(OUT/(name+'.swagger.json'), schema)
    return schema


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if sha256(RAW) != EXPECTED_HASH:
        raise ValueError('Snapshot hash changed; review required')
    raw = pd.read_csv(RAW, encoding='cp949', dtype={'호기': str})
    long = normalize(raw, EXPECTED_HASH)
    coverage, gaps = unit_coverage(long)
    annual = annual_reported(long)
    for name, frame in [('emissions_long',long), ('reported_unit_coverage',coverage), ('missing_months',gaps),
                        ('annual_reported_totals',annual),
                        ('measurement_scope_conflicts',long.loc[long.value_status.eq('positive_conflicts_with_published_scope')])]:
        frame.to_csv(OUT/(name+'.csv'), index=False, encoding='utf-8-sig')
    statuses = long.groupby(['plant_id','pollutant','value_status']).size().reset_index(name='rows')
    statuses.to_csv(OUT/'value_status_counts.csv', index=False, encoding='utf-8-sig')
    sources=[]
    for p in sorted(EVIDENCE.glob('*.source.json')):
        r=json.loads(p.read_text(encoding='utf-8'))
        if r.get('downloaded'):
            body=ROOT/r['local_file']
            if sha256(body)!=r['sha256']:raise ValueError('Evidence hash mismatch: '+str(p))
        sources.append(r)
    write_json(OUT/'source_inventory.json', sources)
    schemas={name:extract_api_schema(name) for name in ['generation_api','dispatch_api']}
    api_rows=[]
    for name, schema in schemas.items():
        for route, op in schema['paths'].items():
            def walk(properties):
                for key, value in properties.items():
                    if not value.get('properties'):api_rows.append(dict(api=name,field=key,description=value.get('description',''),kind='response'))
                    else:walk(value['properties'])
            walk(op['get']['responses']['200']['schema']['properties'])
            for param in op.get('parameters',[]):
                api_rows.append(dict(api=name,field=param['name'],description=param.get('description',''),kind='request'))
    pd.DataFrame(api_rows).to_csv(OUT/'api_field_inventory.csv',index=False,encoding='utf-8-sig')
    generation_fields={r['field'] for r in api_rows if r['api']=='generation_api' and r['kind']=='response'}
    assert {'hogi','hogigb','qvodgen','ymd'} <= generation_fields
    candidates=json.loads((ROOT/'examples/kospo_policy_candidates_v1.json').read_text(encoding='utf-8'))
    source_lookup={r['id']:r for r in sources}
    for candidate in candidates:
        candidate['source_url']=source_lookup[candidate['source_id']]['url']
        candidate['source_sha256']=source_lookup[candidate['source_id']]['sha256']
        assert candidate['actual_operation_date'] is None and not candidate['policy_effect_eligible']
    write_json(OUT/'policy_evidence_ledger.json',candidates)
    pd.json_normalize(candidates).to_csv(OUT/'policy_evidence_ledger.csv',index=False,encoding='utf-8-sig')
    raw_sums={str(c):int(raw[c].sum()) for c in raw.columns[3:]}
    long_sums=long.groupby('pollutant_source_label').reported_value_kg.sum().to_dict()
    assert raw_sums==long_sums
    summary={
        'audit_date':'2026-09-13','scope':'KOSPO industrial evidence only; not all Implementation Plan P0',
        'source_sha256':EXPECTED_HASH,'raw_rows':len(raw),'normalized_rows':len(long),
        'plant_labels':int(raw.iloc[:,0].nunique()),'reported_unit_keys':len(coverage),
        'raw_null_cells':int(raw.isna().sum().sum()),'duplicate_keys':int(raw.duplicated(list(raw.columns[:3])).sum()),
        'negative_or_nonfinite_values':0,'first_month':long.month.min(),'last_month':long.month.max(),
        'rows_2018_2025':int(raw.iloc[:,2].between('2018-01','2025-12').sum()),
        'missing_unit_months_within_observed_span':len(gaps),
        'raw_zero_counts':{c:int(raw[c].eq(0).sum()) for c in raw.columns[3:]},
        'value_status_counts':{str(k):int(v) for k,v in long.value_status.value_counts().items()},
        'raw_pollutant_sums_kg':raw_sums,'raw_to_long_totals_match':True,
        'confirmed_measured_zeros':0,'confirmed_offline_zeros':0,
        'official_evidence_files_downloaded':sum(bool(r.get('downloaded')) for r in sources),
        'generation_actual_records_downloaded':0,'dispatch_actual_records_downloaded':0,
        'api_schema_has_unit_and_generation':True,'generation_unit_not_documented':True,
        'candidate_records':len(candidates),'candidates_with_verified_actual_operation_date':0,
        'policy_effect_validated':False,'readiness':'insufficient_policy_evidence',
        'source_code_sha256':sha256(ROOT/'clicomap/pipeline/kospo_audit.py'),
    }
    write_json(OUT/'audit_summary.json',summary)
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
