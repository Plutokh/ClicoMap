"""Read a versioned historical load profile without requiring road inventories."""
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / 'data/boiler_load/2026-10-23'


def load_boiler_load(path=BUNDLE):
    path = Path(path)
    audit = json.loads((path / 'audit.json').read_text(encoding='utf-8'))
    if set(audit['outputs']) != {'records.json', 'source_manifest.json'}:
        raise ValueError('부하 근거 파일 구성을 확인하세요.')
    for name, digest in audit['outputs'].items():
        if sha256((path / name).read_bytes()).hexdigest() != digest:
            raise ValueError('부하 근거 해시 불일치: ' + name)
    records = json.loads((path / 'records.json').read_text(encoding='utf-8'))
    manifest = json.loads((path / 'source_manifest.json').read_text(encoding='utf-8'))
    if len({s['id'] for s in manifest['sources']}) != len(manifest['sources']):
        raise ValueError('부하 근거 출처가 중복되었습니다.')
    versions = dict(audit['outputs'])
    for name in ('planning/boiler_load.py', 'reporting/boiler_load.py'):
        versions[name] = sha256((ROOT / 'clicomap' / name).read_bytes()).hexdigest()
    return dict(records=records, manifest=manifest, audit=audit, versions=versions)
