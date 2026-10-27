"""Immutable domestic reference facts; none become silent operating inputs."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/indoor_schedule/2026-10-24'


def load_indoor_schedule(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    if set(audit['outputs'])!={'records.json','source_manifest.json'}:raise ValueError('실내 근거 구성 오류')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:raise ValueError('실내 근거 해시 불일치: '+name)
    records=json.loads((path/'records.json').read_text(encoding='utf-8'))
    manifest=json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    if len({r['id'] for r in manifest['sources']})!=len(manifest['sources']):raise ValueError('출처ID 중복')
    versions=dict(audit['outputs'])
    for name in ['planning/indoor_schedule.py','reporting/indoor_schedule.py','planning/policy_workspace.py']:
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(records=records,manifest=manifest,versions=versions,audit=audit)
