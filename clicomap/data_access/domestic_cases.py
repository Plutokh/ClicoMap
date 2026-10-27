"""Read reviewed domestic evidence offline; no runtime scraping or API keys."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/domestic_policy_cases/2026-10-23'


def load_cases(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    for name,expected in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=expected:
            raise ValueError('국내 사례 근거 해시가 변경됐습니다: '+name)
    manifest=json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    cases=json.loads((path/'cases.json').read_text(encoding='utf-8'))['cases']
    if len(cases)!=4 or len({c['id'] for c in cases})!=4 or {c['model'] for c in cases}!={'stack','heat','shore','indoor'}:
        raise ValueError('국내4종 사례의 구성을 확인하세요.')
    sources={r['id']:r for r in manifest['sources']}
    for case in cases:
        for r in case['evidence']+case['costs']:
            if r['source_id'] not in sources: raise ValueError('국내 사례 출처가 누락됐습니다.')
        if any(r['target_match'] for r in case['costs']):
            raise ValueError('이 묶음의 비용은 대상별 완전 원장이 아니므로 자동 전용할 수 없습니다.')
    versions=dict(audit['outputs'])
    for name in ('planning/domestic_cases.py','planning/policy_workspace.py','reporting/domestic_cases.py'):
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(cases=cases,sources=sources,versions=versions,audit=audit,manifest=manifest)
