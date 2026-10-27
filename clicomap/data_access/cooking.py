"""Load frozen paired concentrations; never infer capture fractions from connected tables."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/cooking/2026-10-24'


def load_cooking(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text('utf-8'))
    if set(audit['outputs'])!={'records.json','source_manifest.json'}:raise ValueError('조리매연 근거 구성 오류')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:raise ValueError('조리매연 근거 해시 불일치: '+name)
    records=json.loads((path/'records.json').read_text('utf-8'))
    manifest=json.loads((path/'source_manifest.json').read_text('utf-8'))
    for rows in (records['sites'],records['episodes'],records['pairs'],records['cost_references'],manifest['sources']):
        if len({r['id'] for r in rows})!=len(rows):raise ValueError('조리매연 근거ID 중복')
    if {r['site_id'] for r in records['episodes']}!={r['id'] for r in records['sites']}:
        raise ValueError('조리매연 현장 연결 오류')
    episodes={r['id']:r for r in records['episodes']}
    for row in records['pairs']:
        episode=episodes.get(row['episode_id'])
        if episode is None or (row['site_id'],row['campaign'])!=(episode['site_id'],episode['campaign']):
            raise ValueError('조리매연 회차 연결 오류')
    versions=dict(audit['outputs'])
    for name in ('planning/cooking.py','reporting/cooking.py'):
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(records=records,manifest=manifest,versions=versions,audit=audit)
