"""Load a new reconciliation without rewriting the preceding frozen evidence."""
from hashlib import sha256
import json
from pathlib import Path

from clicomap.data_access.field_costs import load_field_costs

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / 'data/field_settlements/2026-10-23'


def load_field_settlements(path=BUNDLE):
    path = Path(path)
    audit = json.loads((path / 'audit.json').read_text(encoding='utf-8'))
    if set(audit['outputs']) != {'records.json', 'source_manifest.json'}:
        raise ValueError('준공자료 구성 오류')
    for name, digest in audit['outputs'].items():
        if sha256((path / name).read_bytes()).hexdigest() != digest:
            raise ValueError('준공자료 해시 불일치: ' + name)
    old = load_field_costs()
    if audit['upstream_versions'] != old['versions']:
        raise ValueError('이전 동결 현장 근거·모델 버전 변경')
    records = json.loads((path / 'records.json').read_text(encoding='utf-8'))
    manifest = json.loads((path / 'source_manifest.json').read_text(encoding='utf-8'))
    for rows, key in [(records['annual'], 'year'), (records['contracts'], 'id'), (manifest['sources'], 'id')]:
        if len({r[key] for r in rows}) != len(rows):
            raise ValueError('준공 근거 중복: ' + key)
    versions = dict(audit['outputs'])
    versions.update({'upstream/' + k:v for k,v in old['versions'].items()})
    for name in ['planning/field_settlements.py', 'reporting/field_settlements.py']:
        versions[name] = sha256((ROOT / 'clicomap' / name).read_bytes()).hexdigest()
    return dict(records=records, manifest=manifest, sources={s['id']:s for s in manifest['sources']}, versions=versions, audit=audit)
