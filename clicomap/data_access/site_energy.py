"""Load reviewed site energy/cost evidence and fingerprint calculation code."""
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / 'data/site_energy/2026-10-23'


def load_site_energy(path=BUNDLE):
    path = Path(path)
    audit = json.loads((path/'audit.json').read_text(encoding='utf-8'))
    if set(audit['outputs']) != {'source_manifest.json', 'geothermal.json', 'investment_review.json'}:
        raise ValueError('국내 현장 비용·운전 묶음 구성을 확인하세요.')
    for name, digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest() != digest:
            raise ValueError('국내 현장 비용·운전 해시 불일치: ' + name)
    case = json.loads((path/'geothermal.json').read_text(encoding='utf-8'))
    review = json.loads((path/'investment_review.json').read_text(encoding='utf-8'))
    manifest = json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    if sorted(r['month'] for r in case['measurements']) != list(range(1,13)):
        raise ValueError('실측 월 중복·누락')
    if sorted(r['month'] for r in case['household_months']) != list(range(1,13)):
        raise ValueError('가구 추정 월 중복·누락')
    if (case['actual_annual_om_krw'] is not None or case['actual_energy_bill_krw'] is not None
            or case['verified_installation_payment_available']):
        raise ValueError('공개 보고·추정자료를 정산원장으로 바꿀 수 없습니다.')
    versions = dict(audit['outputs'])
    for name in ('planning/site_energy.py', 'reporting/site_energy.py'):
        versions[name] = sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(case=case, review=review, sources={s['id']:s for s in manifest['sources']},
                manifest=manifest, audit=audit, versions=versions)
