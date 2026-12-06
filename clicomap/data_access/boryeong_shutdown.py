"""Read the frozen Boryeong operation, emissions and PM2.5 comparison."""

from csv import DictReader
from datetime import date, timedelta
from hashlib import sha256
import json
from math import isfinite

from .paths import REPOSITORY


BUNDLE = REPOSITORY / 'data/coal_shutdown/2018-03-boryeong'
CASE_ID = 'boryeong-shutdown'
TITLE = '보령화력 1·2호기 가동중단'
QUESTION = '2018년 보령화력 1·2호기 가동중단의 정책 효과를 실제 관측과 검증해줘.'


def _normalized_bytes(name):
    return (BUNDLE / name).read_bytes().replace(b'\r\n', b'\n')


def load_wind():
    protocol = _normalized_bytes('wind-protocol.json')
    result = json.loads(_normalized_bytes('wind-results.json'))
    spec = json.loads(protocol)
    ledger_names = ('wind-daily.csv', 'wind-pairs.csv')
    ledgers = {name: _normalized_bytes(name) for name in ledger_names}
    if (result['version'] != spec['version'] or result['protocol_sha256'] != sha256(protocol).hexdigest()
            or result['source_sha256']['original_daily_inputs'] != sha256(_normalized_bytes('inputs.csv')).hexdigest()
            or result['ledgers'] != {name: sha256(raw).hexdigest() for name, raw in ledgers.items()}):
        raise ValueError('보령 풍향 검증의 절차 또는 원장 식별값이 일치하지 않습니다.')
    parsed = {name: list(DictReader(content.decode('utf-8').splitlines())) for name, content in ledgers.items()}
    return spec, result, parsed['wind-daily.csv'], parsed['wind-pairs.csv']


def load():
    protocol_raw = _normalized_bytes('protocol.json')
    inputs = _normalized_bytes('inputs.csv')
    published = json.loads((BUNDLE / 'published.json').read_bytes())
    result = json.loads((BUNDLE / 'results.json').read_bytes())
    protocol = json.loads(protocol_raw)
    if (result['version'] != protocol['version'] or result['protocol_sha256'] != sha256(protocol_raw).hexdigest()
            or result['inputs_sha256'] != sha256(inputs).hexdigest()
            or protocol['policy'] != published['government_reported_shutdown']):
        raise ValueError('보령 가동중단 검증 원장의 기간 또는 식별값이 일치하지 않습니다.')
    first, last = map(date.fromisoformat, protocol['policy'])
    expected = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
    if expected != [row['date'] for row in result['daily']]:
        raise ValueError('보령 가동중단 일별 농도의 날짜가 일치하지 않습니다.')
    low, high = protocol['applied_holdout']
    scored = []
    for row in result['daily']:
        fit = (row['without'], row['applied'], row['observed'])
        in_eval = low <= row['date'] <= high
        if ((row['applied'] is not None) != (in_eval and row['without'] is not None)
                or any(not isfinite(v) or v < 0 for v in fit if v is not None)):
            raise ValueError('보령 가동중단의 보정 기간과 일별 농도를 확인하세요.')
        if in_eval and all(v is not None for v in fit):
            scored.append(row)
    if len(scored) != result['evaluation']['applied']['days'] or len(scored) < protocol['min_heldout_days']:
        raise ValueError('보령 가동중단 독립 평가 표본 수가 일치하지 않습니다.')
    threshold = protocol['placebo']['detection_threshold_ug_m3']
    if sum(row['delta'] <= -threshold for row in result['placebo']['windows']) != result['placebo']['false_positive_windows']:
        raise ValueError('보령 가동중단 위약 검정 집계를 확인하세요.')
    return protocol, published, result
