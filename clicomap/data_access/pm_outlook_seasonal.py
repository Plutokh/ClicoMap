"""Verified extension of the adopted PM2.5 outlook to a later observation period."""
from hashlib import sha256
from io import BytesIO
import json

import pandas as pd

from .paths import REPOSITORY


BUNDLE = REPOSITORY/'data/adopted_outlook_seasonal/2026-11-11'


def load_may(parent, paths):
    if paths.data_root != (REPOSITORY/'clicomap/data').resolve():
        return None
    study = json.loads((BUNDLE/'evaluation.json').read_text(encoding='utf-8'))
    if (study['inputs']['january_april_input_sha256'] != parent['files']
            or study['inference']['weights_sha256'] != parent['run']['weights_sha256']):
        raise ValueError('채택 모형과 5월 검증 자료의 연결을 확인하세요.')
    data = (BUNDLE/'forecast-ledger.parquet').read_bytes()
    parity = (BUNDLE/'weather-parity.json').read_bytes().replace(b'\r\n', b'\n')
    if (sha256(data).hexdigest() != study['files']['forecast-ledger.parquet']
            or sha256(parity).hexdigest() != study['inputs']['weather_parity_sha256']
            or json.loads(parity)['passed'] is not True):
        raise ValueError('5월 검증 자료가 변경됐습니다.')
    ledger = pd.read_parquet(BytesIO(data))
    start = study['protocol']['targets']['start']
    first_day = ledger.loc[ledger.date.eq(pd.Timestamp(start)), 'region'].nunique()
    if not first_day or first_day != study['may_first_day_unchanged_regions']:
        raise ValueError('5월 검증 자료에서 재현한 첫 날짜의 지역 수를 확인하세요.')
    return ledger, study
