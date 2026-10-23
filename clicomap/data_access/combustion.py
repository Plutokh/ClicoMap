"""Verified stationary factor bundle; existing site/grid bundles remain read only."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/combustion/2026-10-23'


def load_combustion(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    if set(audit['outputs'])!={'source_manifest.json','factors.json'}:
        raise ValueError('연소 계수 묶음 구성 오류')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('연소 계수 해시 불일치: '+name)
    factors=json.loads((path/'factors.json').read_text(encoding='utf-8'))
    manifest=json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    if len({r['id'] for r in factors['factors']})!=len(factors['factors']):
        raise ValueError('연소 계수 중복')
    versions=dict(audit['outputs'])
    for name in ('planning/combustion.py','reporting/combustion.py'):
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(catalog=factors,manifest=manifest,sources={s['id']:s for s in manifest['sources']},
                audit=audit,versions=versions)
