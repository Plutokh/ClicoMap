"""Frozen public visit means and source boundaries, available offline."""
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / 'data/farm_flux/2026-10-24'


def load_farm_flux(path=BUNDLE):
    path = Path(path)
    audit = json.loads((path / 'audit.json').read_text(encoding='utf-8'))
    if set(audit['outputs']) != {'records.json', 'source_manifest.json'}:
        raise ValueError('농축산 근거 구성 오류')
    for name, digest in audit['outputs'].items():
        if sha256((path / name).read_bytes()).hexdigest() != digest:
            raise ValueError('농축산 근거 해시 불일치: ' + name)
    records = json.loads((path / 'records.json').read_text(encoding='utf-8'))
    manifest = json.loads((path / 'source_manifest.json').read_text(encoding='utf-8'))
    if len({r['id'] for r in records['observations']}) != len(records['observations']):
        raise ValueError('측정회차 중복')
    versions = dict(audit['outputs'])
    for name in ('planning/farm_flux.py', 'reporting/farm_flux.py'):
        versions[name] = sha256((ROOT / 'clicomap' / name).read_bytes()).hexdigest()
    return dict(records=records, manifest=manifest, audit=audit, versions=versions)
