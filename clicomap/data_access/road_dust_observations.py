"""Read frozen KECO mobile-road PM10 observations for matching segments."""
from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path


BUNDLE = Path(__file__).resolve().parents[2]/'data/road_treatment/2026-11-12'
SHA256 = '5d7f83abac5ce0b28333542d4b56581f09a7e4c4d3ea8eeb1d35485b2329f3f6'
PUBLIC_URL = 'https://www.cleanroad.or.kr/main/dataOpen.do'


@lru_cache(maxsize=1)
def _catalog(path):
    payload = path.read_bytes()
    if sha256(payload).hexdigest() != SHA256:
        raise ValueError('도로 관측 자료의 식별값이 다릅니다.')
    return json.loads(payload)


def by_segment(region):
    """Keep reverse directions and different endpoints as distinct series."""
    data = _catalog(BUNDLE/'observations.json')
    segments = defaultdict(list)
    for row in data['observations']:
        if row['region'] == region:
            segments[row['road'], row['origin'], row['destination']].append(deepcopy(row))
    return {key: sorted(rows, key=lambda row: (row['date'], row['time'])) for key, rows in sorted(segments.items())}
