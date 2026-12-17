"""Reference inputs for the cross-sector budget screen. No implicit local efficacy."""
import json
from hashlib import sha256

from .policy_research import BUNDLE
from .policy_portfolio import load_portfolio
from .sector_public_reference import load_inputs
from clicomap.planning.ulsan_namgu_road_reference import REGION


def paths():
    raw = (BUNDLE / 'policy_catalog.json').read_bytes()
    expected = json.loads((BUNDLE / 'audit.json').read_text(encoding='utf8'))['outputs']['policy_catalog.json']
    if expected not in (sha256(raw).hexdigest(), sha256(raw.replace(b'\r\n', b'\n')).hexdigest()):
        raise ValueError('정책 목록의 원본과 검토 기록이 다릅니다.')
    return [dict(id=p['id'], name=p['name'], sector=p['sector'], endpoint=p['endpoint'],
                 aliases=p['aliases'], needs=' · '.join(p['required_local_data']))
            for p in json.loads(raw)['entries']]


def load(region):
    bundle = dict(paths=paths(), unavailable={})
    for name, loader in [('transport', lambda: load_portfolio()['catalog']),
                         ('sector', lambda: load_inputs(local_ulsan=region == REGION))]:
        try:
            bundle[name] = loader()
        except (OSError, ValueError):
            bundle['unavailable'][name] = '공개자료 파일 또는 검증 기록 확인 필요'
    return bundle
