"""Load KMA's verified 2025 visual-observation dates for Hongseong 177."""

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path


PATH = Path(__file__).resolve().parents[1]/'data/static/hongseong-dust-2025.json'
DIGEST = '3f1ace6dfbeaf4e52610cae7147173821206ee819bb5cb89072f6f6480f754d5'
DAILY_URL = 'https://www.weather.go.kr/w/hazard/dust/dust-obs-days.do?type=2&stnId=177&year=2025'
MONTHLY_URL = 'https://www.weather.go.kr/w/hazard/dust/dust-obs-days.do?type=1&stnId=177'


@lru_cache(maxsize=1)
def load():
    try:
        raw = PATH.read_bytes()
    except OSError as err:
        raise ValueError('보관한 홍성 177 황사 목측 날짜 자료를 읽을 수 없습니다.') from err
    if sha256(raw).hexdigest()!=DIGEST:
        raise ValueError('보관한 홍성 177 황사 목측 자료가 검토본과 일치하지 않습니다.')
    return json.loads(raw)
