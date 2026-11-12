"""Verified transcription of the third seasonal program's paired road measurements."""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from .road_dust_observations import BUNDLE


PATH = BUNDLE / 'cleaning-study.json'
SHA256 = '99c6581599992f8b9a4554bb232e0d305f0d628c77a2c2c43874f865dcd1d9bd'


@lru_cache(maxsize=2)
def read(path: Path):
    content = path.read_bytes()
    if sha256(content).hexdigest() != SHA256:
        raise ValueError('도로 청소 전후 현장 자료의 식별값이 다릅니다.')
    return json.loads(content)
