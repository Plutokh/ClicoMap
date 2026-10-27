"""Load reviewed program estimates and versioned source context without mutating originals."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/voc/2026-10-24'


def load_voc(path=BUNDLE):
    path=Path(path);audit=json.loads((path/'audit.json').read_text('utf-8'))
    if set(audit['outputs'])!={'records.json','source_manifest.json'}:raise ValueError('VOC 근거 구성 오류')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:raise ValueError('VOC 근거 해시 불일치: '+name)
    records=json.loads((path/'records.json').read_text('utf-8'));manifest=json.loads((path/'source_manifest.json').read_text('utf-8'))
    for rows in (records['records'],records['cost_references'],records['current_inventory_context'],manifest['sources']):
        if len({r['id'] for r in rows})!=len(rows):raise ValueError('VOC 근거 ID 중복')
    costs={c['id']:c for c in records['cost_references']}
    for row in records['records']:
        if row['cost_reference_id'] is not None:
            cost=costs.get(row['cost_reference_id'])
            if cost is None or row['year']!=cost['year']:raise ValueError('VOC 비용 코호트 연결 오류')
    versions=dict(audit['outputs'])
    for name in ('planning/voc.py','reporting/voc.py'):versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(records=records,manifest=manifest,versions=versions,audit=audit)
