"""Read the reviewed station-day extract without loading research-sized raw files."""

from functools import lru_cache
from hashlib import sha256
import json

from .paths import REPOSITORY


PATH = 'data/neighbor_pm_observations/seosan-dangjin-2025.json'
DIGEST = '0c0a8378adf6ed10b4706651d939240c6bb720835df1a6c881f325857394d53c'


@lru_cache(maxsize=1)
def load_archive():
    raw = (REPOSITORY / PATH).read_bytes()
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError('검토한 서산·당진 시간 관측 집계의 지문과 다릅니다.')
    return json.loads(raw)
