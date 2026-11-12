"""Verified extension of the adopted PM2.5 outlook to a later observation period."""
from hashlib import sha256
from io import BytesIO
import json

import numpy as np
import pandas as pd

from .paths import REPOSITORY


BUNDLE = REPOSITORY/'data/adopted_outlook_seasonal/2026-11-11'
TRACE_TERMS = ('intercept', 'prior_pm', 'calendar', 'weather', 'floor')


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
    trace_file = 'may02-point-trace.csv'
    trace_bytes = (BUNDLE/trace_file).read_bytes().replace(b'\r\n', b'\n')
    if sha256(trace_bytes).hexdigest() != study['files'][trace_file]:
        raise ValueError('중심 예측 계산 기록이 변경됐습니다.')
    trace = pd.read_csv(BytesIO(trace_bytes), dtype={'region': str}).set_index('region').sort_index()
    event = study['event_trace']
    case = ledger.loc[ledger.date.eq(pd.Timestamp(event['date']))].set_index('region').sort_index()
    terms = trace[list(TRACE_TERMS)]
    outputs = ['previous', 'center', 'hybrid_upper', 'observed']
    if (len(trace) != event['rows'] or not trace.index.is_unique or not trace.index.equals(case.index)
            or not np.isfinite(terms).all().all()
            or not np.allclose(terms.sum(axis=1), case.center, rtol=1e-9, atol=1e-9)
            or not np.allclose(trace[outputs], case[outputs], rtol=1e-9, atol=1e-9)):
        raise ValueError('중심 예측 계산 기록과 일별 예측 원장을 확인하세요.')
    return ledger, study, trace


def load_summer(may, may_study):
    directory = BUNDLE/'summer'
    study = json.loads((directory/'evaluation.json').read_text(encoding='utf-8'))
    inputs = study['inputs']
    previous = may_study['inputs']
    if (inputs['may_ledger_sha256'] != may_study['files']['forecast-ledger.parquet']
            or inputs['observations_sha256'] != previous['seoul_observations_sha256']
            or inputs['historical_input_hashes']['january_april_input_sha256'] != previous['january_april_input_sha256']
            or any(study['inference'][key] != may_study['inference'][key]
                   for key in ('weights_sha256', 'config_sha256', 'context_days', 'code_revision'))):
        raise ValueError('채택 모형과 여름 검증 자료의 연결을 확인하세요.')

    def verified_file(name, expected, *, normalize_text=False):
        content = (directory/name).read_bytes()
        if normalize_text:
            content = content.replace(b'\r\n', b'\n')
        if sha256(content).hexdigest() != expected:
            raise ValueError('여름 검증 자료가 변경됐습니다.')
        return content

    protocol = json.loads(verified_file('validation-protocol.json', study['protocol_sha256'], normalize_text=True))
    weather = json.loads(verified_file('weather-evidence.json', inputs['weather_evidence_sha256'], normalize_text=True))
    data = verified_file('forecast-ledger.parquet', study['ledger_sha256'])
    ledger = pd.read_parquet(BytesIO(data))
    dates = pd.date_range(protocol['targets']['start'], protocol['targets']['end'])
    size = len(dates)*may.region.nunique()
    thresholds = may.groupby('region').training_p80.first()
    if (len(ledger) != size or len(ledger) != weather['rows'] or len(ledger) != study['paired_rows']
            or weather['weather_sha256'] != inputs['weather_sha256']
            or set(ledger.region) != set(may.region) or set(ledger.date) != set(dates)
            or ledger.duplicated(['region', 'date']).any()
            or not np.isfinite(ledger[['observed', 'center', 'hybrid_lower', 'hybrid_upper']]).all().all()
            or not ledger.center.between(ledger.hybrid_lower, ledger.hybrid_upper).all()
            or not ledger.training_p80.eq(ledger.region.map(thresholds)).all()):
        raise ValueError('여름 검증 원장의 날짜, 지역, 관측과 예측을 확인하세요.')
    return ledger
