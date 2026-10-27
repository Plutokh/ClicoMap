"""Hash-checked annual power-plant records, distinct from older proxy tables."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/power_actuals/2026-10-23'


def load_power_actuals(path=BUNDLE):
    path=Path(path);audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    required={'source_manifest.json','plant_records.json','source_cells.json','cost_review.json'}
    if set(audit['outputs'])!=required:raise ValueError('발전사 실적 묶음 구성을 확인하세요.')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('발전사 실적 근거 해시 불일치: '+name)
    plants=json.loads((path/'plant_records.json').read_text(encoding='utf-8'))
    costs=json.loads((path/'cost_review.json').read_text(encoding='utf-8'))
    manifest=json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    ids=[r['id'] for r in plants['records']]
    if len(ids)!=len(set(ids)) or not ids:raise ValueError('발전소ID 중복·누락')
    if any(r['pm25_kg_mwh'] is not None for r in plants['records']):
        raise ValueError('총먼지 실적을 PM2.5로 채울 수 없습니다.')
    if costs['complete_site_cost_ledgers']!=0 or any(r['actual_installation_krw'] is not None or r['paid_receipt_available'] for r in costs['records']):
        raise ValueError('계획자료는 실제 정산으로 승인되지 않았습니다.')
    versions=dict(audit['outputs'])
    for name in ('planning/power_actuals.py','reporting/power_actuals.py','planning/matched_cases.py','reporting/energy_profiles.py'):
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(plants=plants,costs=costs,sources={s['id']:s for s in manifest['sources']},
                manifest=manifest,audit=audit,versions=versions)
