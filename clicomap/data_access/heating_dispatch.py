"""Read-only reuse of the certified panel plus separately reviewed source exclusions."""
from hashlib import sha256
import json
from pathlib import Path

from clicomap.data_access.heating_certificates import load_heating_certificates, BUNDLE as CERTIFICATES

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / 'data/heating_dispatch/2026-10-24'


def load_heating_dispatch(path=BUNDLE):
    path = Path(path)
    audit = json.loads((path/'audit.json').read_text('utf-8'))
    if set(audit['outputs']) != {'source_review.json','source_manifest.json'}:
        raise ValueError('난방 용량 검토 근거 구성 오류')
    if set(audit['reused_outputs']) != {'records.json','source_manifest.json','audit.json'}:
        raise ValueError('재사용 인증 근거 구성 오류')
    for root, digests in ((path,audit['outputs']),(CERTIFICATES,audit['reused_outputs'])):
        for name, digest in digests.items():
            if sha256((root/name).read_bytes()).hexdigest() != digest:
                raise ValueError('난방 용량 검토 근거 해시 불일치: '+name)
    data = load_heating_certificates()
    data['review'] = json.loads((path/'source_review.json').read_text('utf-8'))
    manifest = json.loads((path/'source_manifest.json').read_text('utf-8'))
    data['manifest']['sources'].extend(manifest['sources'])
    data['versions'] = {'certificates/'+k:v for k,v in data['versions'].items()}
    data['versions'].update(audit['outputs'])
    for name in ('planning/heating_dispatch.py','reporting/heating_dispatch.py'):
        data['versions'][name] = sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    data['dispatch_audit'] = audit
    return data
