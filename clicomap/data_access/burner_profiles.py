"""Load reviewed measurements without changing frozen inventory/cost evidence."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/burner_profiles/2026-10-23'


def load_burner_profiles(path=BUNDLE):
    path=Path(path);audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    names={'profiles.json','heating_context.json','particle_scope_audit.json','source_manifest.json'}
    if set(audit['outputs'])!=names:raise ValueError('설비 측정계수 묶음 구성 오류')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('설비 측정계수 해시 불일치: '+name)
    def read(name):return json.loads((path/name).read_text(encoding='utf-8'))
    profiles=read('profiles.json');manifest=read('source_manifest.json')
    if len({p['id'] for p in profiles['profiles']})!=len(profiles['profiles']):
        raise ValueError('측정계수 중복')
    versions=dict(audit['outputs'])
    for name in ('planning/burner_profiles.py','reporting/burner_profiles.py'):
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(profiles=profiles,context=read('heating_context.json'),particle_audit=read('particle_scope_audit.json'),
        manifest=manifest,sources={s['id']:s for s in manifest['sources']},versions=versions,audit=audit)
