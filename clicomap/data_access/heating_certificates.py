"""Verified certification snapshot and read-only reuse of fuel/grid evidence."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from clicomap.data_access.combustion import load_combustion
from clicomap.data_access.power_actuals import load_power_actuals

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/heating_certificates/2026-10-23-v2'


def load_heating_certificates(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    if set(audit['outputs'])!={'records.json','source_manifest.json'}:
        raise ValueError('난방 인증 근거 구성 오류')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('난방 인증 근거 해시 불일치: '+name)
    if 'prior_revision' in audit:
        prior=ROOT/'data/heating_certificates/2026-10-23'
        if audit['prior_revision']['path']!=prior.relative_to(ROOT).as_posix() or any(
            sha256((prior/n).read_bytes()).hexdigest()!=v for n,v in audit['prior_revision']['outputs'].items()):
            raise ValueError('이전 난방 인증 자료판 보존 해시 불일치')
    records=json.loads((path/'records.json').read_text(encoding='utf-8'))
    manifest=json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    for rows in (records['heatpumps'],records['boilers'],records['conditions'],manifest['sources']):
        if len({r['id'] for r in rows})!=len(rows):
            raise ValueError('난방 인증 근거 ID 중복')
    combustion=load_combustion(); power=load_power_actuals()
    heat_values=deepcopy(combustion['catalog']['heat_values'])
    grid=[]
    for p in power['plants']['records']:
        if not p['boundary_review_required']:
            grid.append(dict(id=p['id'],label=f"{p['year']}년 {p['name']} 연간 실적 대용",
                nox_kg_mwh=p['NOx']['intensity_tonnes_gwh']['value'],pm25_kg_mwh=None,
                year=p['year'],rounding_quantum=p['rounding_quantum_tonnes_gwh'],
                source_id=p['source_id'],locator=p['locator'],status=p['evidence_type']))
    manifest['sources'].extend(deepcopy(combustion['sources'][h['source_id']]) for h in heat_values)
    manifest['sources'].extend(deepcopy(list(power['sources'].values())))
    versions=dict(audit['outputs'])
    for prefix,material in [('combustion/',combustion),('power_actuals/',power)]:
        versions.update({prefix+k:v for k,v in material['versions'].items()})
    for name in ('planning/heating_certificates.py','reporting/heating_certificates.py'):
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(records=records,manifest=manifest,versions=versions,audit=audit,heat_values=heat_values,grid=grid)
