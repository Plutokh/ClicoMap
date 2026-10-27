"""Compose verified annual ship records and a separately labelled engine proxy."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from .matched_cases import load_cases
from .power_boundary import load_power_boundary

ROOT = Path(__file__).resolve().parents[2]


def load_shore_power():
    cases = load_cases()
    boundary = load_power_boundary()
    matches = [c for c in cases['cases'] if c['id'] == 'nara_2019_2023']
    if len(matches) != 1 or matches[0]['method'] != 'metered_shore':
        raise ValueError('나라호 연도별 전력·요금 근거를 확인하세요.')
    sources = deepcopy(cases['sources'])
    for key, value in boundary['sources'].items():
        if key in sources and value != sources[key]:
            raise ValueError('항만 근거의 출처 ID가 충돌합니다.')
        sources[key] = deepcopy(value)
    used = {p['source_id'] for p in matches[0]['evidence'] + matches[0]['costs'] + matches[0]['parameters']
            if p['source_id']} | {boundary['engine']['source_id']}
    sources = {key: value for key, value in sources.items() if key in used}
    if set(sources) != used:
        raise ValueError('항만 현장·연비 곡선의 출처가 누락됐습니다.')
    versions = {f'{prefix}/{key}': value
                for prefix, data in [('matched', cases), ('boundary', boundary)]
                for key, value in data['versions'].items()}
    for name in ('data_access/shore_power.py', 'assistant/shore_power.py',
                 'planning/shore_power.py', 'reporting/shore_power.py'):
        versions[name] = sha256((ROOT / 'clicomap' / name).read_bytes()).hexdigest()
    return dict(case=deepcopy(matches[0]), engine=deepcopy(boundary['engine']),
                sources=sources, versions=versions)
