"""Load the frozen evidence of notices, recorded actions and repeat measurements."""
from hashlib import sha256
from io import BytesIO
import json

import pandas as pd

from .paths import REPOSITORY


DATA = REPOSITORY/'data/road_action_followups/2026-11-11'


def load_followups():
    report = json.loads((DATA/'action-match-results.json').read_text(encoding='utf-8'))
    body = (DATA/'matched-actions.csv').read_bytes().replace(b'\r\n', b'\n')
    if sha256(body).hexdigest() != report['ledger_sha256']:
        raise ValueError('도로별 재측정 자료가 변경됐습니다.')
    rows = pd.read_csv(BytesIO(body), dtype={'notice': int})
    matched = rows.status.eq('matched')
    if (len(rows) != report['total']['entries'] or rows.duplicated(['quarter', 'notice']).any()
            or int(matched.sum()) != report['total']['matched'] or rows.loc[matched, 'after_at'].isna().any()):
        raise ValueError('도로별 초과 알림과 재측정 자료가 일치하는지 확인하세요.')
    return rows, report
