"""Read the checked observations for the 2018 Gwanak road study."""
from functools import lru_cache
from hashlib import sha256
import json

from .road_dust_observations import BUNDLE


PATH = BUNDLE/'gwanak-hourly.json'
SHA256 = '58ccd5c8d92c4a7e29b66c66d5444ea035626ea311426d2586675ff938261245'


@lru_cache(maxsize=2)
def read(path):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != SHA256:
        raise ValueError('남부순환로 시간별 공개 자료의 식별값이 다릅니다.')
    return json.loads(raw)
