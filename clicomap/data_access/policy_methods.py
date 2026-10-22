"""Method-only evidence and executable version fingerprints."""
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT/'data/policy_methods/2026-10-23'


def load_methods(path=BUNDLE):
    path = Path(path)
    audit = json.loads((path/'audit.json').read_text(encoding='utf-8'))
    payload = (path/'source_manifest.json').read_bytes()
    if sha256(payload).hexdigest() != audit['source_manifest_sha256']:
        raise ValueError('정책 물리식 출처 목록의 해시가 변경됐습니다.')
    manifest = json.loads(payload)
    # The 980-byte PURL response is a redirect wrapper, never a technical text.
    sources = [dict(r, role='공개 기술식 근거; 지역 실측·사업 단가 아님')
               for r in manifest['sources'] if r['name'].endswith('.pdf')]
    versions = {'method_manifest': audit['source_manifest_sha256']}
    for name in ('planning/policy_workspace.py', 'reporting/policy_workspace.py'):
        versions[name] = sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(sources=sources, versions=versions)
