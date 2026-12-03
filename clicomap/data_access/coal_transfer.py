"""Verified public stock ledger for Boryeong's delivered and dry mass bases."""

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path


PATH = Path(__file__).resolve().parents[2]/'data/coal_transfer/2026-11-22/boryeong-fuel.json'
SNAPSHOT_SHA256 = 'c577dbf66b28d31da8eb82be692b2884130e71eab2a8a8ae116d434a3d40b608'
SOURCE = dict(title='한국중부발전 · 발전소별 월간 연료 입출고 및 재고',
              url='https://www.data.go.kr/data/15155623/fileData.do')


@lru_cache(maxsize=1)
def _load():
    raw = PATH.read_bytes()
    if sha256(raw).hexdigest()!=SNAPSHOT_SHA256:
        raise ValueError('보령 월별 연료 공개자료의 무결성을 확인해 주세요.')
    return json.loads(raw)


def evidence(basis,month=None):
    data = _load()
    subset = data['records'][basis]
    record = next((row for row in subset if row['month']==month),None)
    return dict(meta={key:value for key,value in data.items() if key!='records'},
                record=dict(record) if record else None,series=[dict(row) for row in subset])
