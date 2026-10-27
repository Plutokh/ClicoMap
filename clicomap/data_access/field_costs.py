"""Read frozen site/year, project and public award boundaries."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/field_costs/2026-10-23'

def load_field_costs(path=BUNDLE):
    path=Path(path)
    def read(n):return json.loads((path/n).read_text(encoding='utf-8'))
    audit=read('audit.json')
    names={'site.json','projects.json','contracts.json','source_manifest.json'}
    if set(audit['outputs'])!=names:raise ValueError('현장 비용 근거 구성 오류')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:raise ValueError('현장 비용 해시 불일치: '+name)
    site=read('site.json');projects=read('projects.json');manifest=read('source_manifest.json')
    if len({x['year'] for x in site['annual']})!=len(site['annual']):raise ValueError('현장 연도 중복')
    if len({x['id'] for x in projects['projects']})!=len(projects['projects']):raise ValueError('투자사업 중복')
    equipment=[e for p in projects['projects'] for e in p['equipment']]
    if len(equipment)!=len(set(equipment)):raise ValueError('사업별 대상 호기 중복')
    versions=dict(audit['outputs'])
    for name in ['planning/field_costs.py','reporting/field_costs.py']:
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(site=site,projects=projects,contracts=read('contracts.json'),manifest=manifest,
        sources={s['id']:s for s in manifest['sources']},versions=versions,audit=audit)
