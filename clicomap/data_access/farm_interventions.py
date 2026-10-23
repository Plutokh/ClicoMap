"""Offline domestic intervention contexts; no changes to the visit-mean bundle."""
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / 'data/farm_interventions/2026-10-24'


def load_farm_interventions(path=BUNDLE):
    path = Path(path)
    audit = json.loads((path/'audit.json').read_text(encoding='utf-8'))
    if set(audit['outputs']) != {'records.json', 'source_manifest.json'}:
        raise ValueError('실증 조건 근거 구성 오류')
    for name, digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest() != digest:
            raise ValueError('실증 조건 근거 해시 불일치: '+name)
    records = json.loads((path/'records.json').read_text(encoding='utf-8'))
    manifest = json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    if len({x['id'] for x in records['cases']}) != len(records['cases']):
        raise ValueError('실증 조건ID 중복')
    versions = dict(audit['outputs'])
    for name in ('planning/farm_interventions.py','reporting/farm_interventions.py'):
        versions[name] = sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(records=records, manifest=manifest, audit=audit, versions=versions)
