"""Read KECO's public alert/registration records without inferring work."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json

from .road_dust_observations import BUNDLE


SHA256 = '90bb57ebb12ddd12f5c3db0a8d85d8bd23b92e0caedd84ab6aec359c94f35ed7'
REGISTER = 'https://www.cleanroad.or.kr/main/refList.do'
DISTRICTS = {'11680': ('서울', '강남구'), '29170': ('광주', '북구')}


@lru_cache(maxsize=1)
def _load(path):
    payload = path.read_bytes()
    if sha256(payload).hexdigest() != SHA256:
        raise ValueError('도로 청소 등록 자료의 식별값이 다릅니다.')
    return json.loads(payload)


def registered_for(region):
    district = DISTRICTS.get(region)
    if district is None:
        return []
    catalog = _load(BUNDLE/'registered-actions.json')
    sources = {source['quarter']: source['url'] for source in catalog['sources']}
    return [dict(deepcopy(row), source=sources[row['quarter']]) for row in catalog['alerts']
            if (row['province'], row['district']) == district]
