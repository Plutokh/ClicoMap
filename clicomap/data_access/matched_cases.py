"""Verified offline supplemental cases; the original four-case bundle is frozen."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/matched_policy_cases/2026-10-23'


def load_cases(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    for name,digest in audit['outputs'].items():
        if Path(name).name!=name or sha256((path/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('추가 현장 근거 해시가 일치하지 않습니다: '+name)
    cases=json.loads((path/'cases.json').read_text(encoding='utf-8'))['cases']
    if len(cases)!=4 or len({c['id'] for c in cases})!=4:
        raise ValueError('추가 현장 사례 구성을 확인하세요.')
    manifest=json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    sources={r['id']:r for r in manifest['sources']}
    for c in cases:
        if c['complete_installation_operating_ledger'] or c['verified_paid_receipts_available']:
            raise ValueError('이 검토 묶음은 완전 정산 원장으로 승인되지 않았습니다.')
        for r in c['evidence']+c['costs']+c['parameters']:
            if r['source_id'] is not None and r['source_id'] not in sources:
                raise ValueError('추가 현장 출처가 누락됐습니다.')
            if r['status']=='미확보' and r['value'] is not None:
                raise ValueError('미확보 자료를 수치로 채울 수 없습니다.')
    versions=dict(audit['outputs'])
    for name in ('planning/matched_cases.py','reporting/matched_cases.py'):
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(cases=cases,sources=sources,audit=audit,manifest=manifest,versions=versions)
