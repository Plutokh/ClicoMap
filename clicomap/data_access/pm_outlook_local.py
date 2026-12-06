"""Load the independently held-out May–July check for two non-Seoul districts."""
from hashlib import sha256
from io import BytesIO
import json

import numpy as np
import pandas as pd

from .paths import REPOSITORY


BUNDLE = REPOSITORY/'data/adopted_outlook_seasonal/2026-11-11/non-seoul-extension'
REGIONS = ('41115', '47130')


def load_local_holdout(parent):
    study = json.loads((BUNDLE/'evaluation.json').read_text(encoding='utf-8'))
    original = study['prepare']['original_ledgers']
    model_keys = ('weights_sha256', 'config_sha256', 'context_days', 'code_revision')
    if (original != parent['files'] or study['prepare']['selection_sha256'] != parent['inputs']['selection_sha256']
            or any(study['inference'][key] != parent['run'][key] for key in model_keys)):
        raise ValueError('채택 모형과 지역 검증 원장을 확인하세요.')

    def verified(name, expected, *, text=False):
        data = (BUNDLE/name).read_bytes()
        if text:
            data = data.replace(b'\r\n', b'\n')
        if sha256(data).hexdigest() != expected:
            raise ValueError('지역 검증 자료가 변경됐습니다.')
        return data

    protocol = json.loads(verified('protocol.json', study['protocol_sha256'], text=True))
    sources = {name: json.loads(verified(name, study['files'][name], text=True))
               for name in ('observation-evidence.json', 'weather-evidence.json')}
    data = verified('forecast-ledger.parquet', study['files']['forecast-ledger.parquet'])
    ledger = pd.read_parquet(BytesIO(data))
    dates = pd.date_range(*protocol['dates'])
    actual = pd.MultiIndex.from_frame(ledger[['region', 'date']]).sort_values()
    expected = pd.MultiIndex.from_product([REGIONS, dates], names=['region', 'date'])
    predicted = ledger.loc[ledger.center.notna()]
    numeric = ['center', 'hybrid_lower', 'hybrid_upper', 'previous', 'training_p80']
    if (not actual.equals(expected) or set(protocol['districts']) != set(REGIONS)
            or study['first_day_parity'] != len(REGIONS)
            or sources['observation-evidence.json']['official_monthly_station_checks'] != 12
            or any(source['rows'] != len(ledger) for source in sources.values())
            or int(ledger.observed.isna().sum()) != study['missing_target_days']
            or int(ledger.center.isna().sum()) != study['missing_forecast_days']
            or not np.isfinite(predicted[numeric]).all().all()
            or not predicted.center.between(predicted.hybrid_lower, predicted.hybrid_upper).all()
            or not ledger.station_count.between(0, ledger.registered_stations).all()
            or not ledger.station_count.gt(0).eq(ledger.observed.notna()).all()
            or not ledger.confirmed_station_hours.eq(0).all()):
        raise ValueError('지역 검증의 날짜, 관측 또는 예측 값을 확인하세요.')
    traces = study['high_event_traces']
    for region, trace in traces.items():
        case = ledger.loc[ledger.region.eq(region) & ledger.date.eq(pd.Timestamp(trace['date']))]
        terms = [trace[key] for key in ('intercept', 'prior_pm', 'calendar', 'weather', 'floor')]
        if (len(case) != 1 or not np.isclose(case.center.iloc[0], sum(terms), atol=1e-9, rtol=1e-9)
                or not np.isclose(case.center.iloc[0], trace['center'], atol=1e-9, rtol=1e-9)
                or not np.isclose(case.hybrid_upper.iloc[0], trace['center']+trace['upper_increment'], atol=1e-9, rtol=1e-9)
                or not case.observed.iloc[0] > max(35, case.hybrid_upper.iloc[0])):
            raise ValueError('고농도 사례의 계산 기록을 확인하세요.')
    return ledger, protocol, traces
