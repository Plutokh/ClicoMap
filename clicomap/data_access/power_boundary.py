"""Read-only, hash-checked electricity and engine reference evidence."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/power_boundary/2026-10-23'


def load_power_boundary(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    required={'source_manifest.json','power_factors.json','engine_curve.json','inventory_context.json'}
    if set(audit['outputs'])!=required:
        raise ValueError('전력·부하 근거 묶음 구성을 확인하세요.')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('전력·부하 근거 해시 불일치: '+name)
    data={key:json.loads((path/name).read_text(encoding='utf-8')) for key,name in
          [('power','power_factors.json'),('engine','engine_curve.json'),('inventory','inventory_context.json')]}
    manifest=json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    data['sources']={r['id']:r for r in manifest['sources']}
    ids=[r['id'] for r in data['power']['factors']]
    if len(ids)!=len(set(ids)) or not ids:
        raise ValueError('전력 계수 ID가 중복되거나 누락됐습니다.')
    for r in data['power']['factors']+[data['engine'],data['inventory']]:
        if r['source_id'] not in data['sources']:
            raise ValueError('전력·부하 원문 연결 누락')
    data['versions']=dict(audit['outputs'])
    for name in ('planning/energy_profiles.py','reporting/energy_profiles.py'):
        data['versions'][name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    data['manifest']=manifest;data['audit']=audit
    return data
