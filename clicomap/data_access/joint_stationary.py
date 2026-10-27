"""Read the reviewed joint coefficient table; calculations take snapshots only."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/joint_stationary/2026-10-27/factors.json'
DIGEST='560cd0786af005450f84e24b44d1327bd74340b92a341878dcecbe24f664f388'


def load_joint_stationary(path=BUNDLE):
    data=Path(path).read_bytes()
    if sha256(data).hexdigest()!=DIGEST:
        raise ValueError('공동 연소·전력 계수의 검수 지문이 다릅니다.')
    catalog=json.loads(data)
    if catalog['version']!='stationary_joint_factors_v1' or catalog['schema']!=1:
        raise ValueError('공동 연소·전력 계수 판본이 다릅니다.')
    return dict(catalog=catalog,version=dict(version=catalog['version'],sha256=DIGEST),sources=catalog['sources'])
