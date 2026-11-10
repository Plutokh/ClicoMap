"""Compare forecast errors on exactly matched archived dates."""
from datetime import date, timedelta
from math import ceil

import numpy as np

from clicomap.planning.regional_forecast_focus import METHODS


BLOCK = 7
DRAWS = 1000
METRICS = (
    ('mae', '평균절대오차', 'µg/m³'),
    ('coverage', '범위 포함률', '%p'),
    ('interval', '구간 점수', '점'),
    ('bias', '평균편향', 'µg/m³'),
    ('underprediction', '과소예측 비율', '%p'),
    ('overprediction', '과대예측 비율', '%p'),
)
INTENT = {'coverage': 'coverage', 'range': 'interval', 'bias': 'bias',
          'underprediction': 'underprediction', 'overprediction': 'overprediction'}
NOTE = ('같은 날짜의 지역을 함께 묶어 7일 단위로 재표집한 95% 차이 범위입니다. '
        '내일의 농도 범위나 정책 효과의 불확실성과는 구분합니다.')


def validate_pair(pair):
    if (not isinstance(pair, (list, tuple)) or len(pair) != 2
            or any(not isinstance(model, str) or model not in METHODS for model in pair) or pair[0] == pair[1]):
        raise ValueError('같은 관측으로 비교할 서로 다른 예보 방법 두 가지를 알려주세요.')
    return list(pair)


def _record(row):
    observed, point = row['observed'], row['predicted']
    low, high = row['lower'], row['upper']
    error = point-observed
    return np.array((abs(error), 100*float(low <= observed <= high),
                     high-low + 20*(max(low-observed, 0) + max(observed-high, 0)), error,
                     100*float(error < 0), 100*float(error > 0)))


def build(doc, pair, *, all_metrics=False):
    first, second = validate_pair(pair)
    horizon = doc['input_clock']['horizon']
    ledgers = {name: {} for name in pair}
    for row in doc['daily']:
        model = row['model']
        if row['horizon'] != horizon or model not in ledgers:
            continue
        identity = row['region'], row['date']
        if identity in ledgers[model]:
            raise ValueError('같은 예보의 날짜·지역 기록이 중복됐습니다.')
        ledgers[model][identity] = row
    a, b = ledgers[first], ledgers[second]
    if not a or a.keys() != b.keys():
        raise ValueError('이 관측 시점에서 두 예보의 공통 원장이 없습니다. 관측 시점이나 예보 방법을 바꿔 주세요.')
    start = date.fromisoformat(doc['start'])
    count = (date.fromisoformat(doc['end']) - start).days + 1
    totals = np.zeros((count, len(METRICS)+1))
    for key, one in a.items():
        other = b[key]
        if any(one[field] != other[field] for field in ('observed', 'selected', 'latest_observation_date')):
            raise ValueError('두 예보의 관측값·날짜·자료 시점이 일치해야 합니다.')
        if one['selected']:
            offset = (date.fromisoformat(key[1])-start).days
            if not 0 <= offset < count:
                raise ValueError('비교 기간 밖 관측이 들어 있습니다.')
            totals[offset, 0] += 1
            totals[offset, 1:] += _record(one) - _record(other)
    hits = totals[:, 0].sum()
    dates = np.count_nonzero(totals[:, 0])
    weeks = len({idx//BLOCK for idx in np.flatnonzero(totals[:, 0])})
    available = count >= 4*BLOCK and dates >= 5 and weeks >= 4
    bounds = [None] * len(METRICS)
    valid_count = 0
    if available:
        starts = np.random.default_rng(8294).integers(count, size=(DRAWS, ceil(count/BLOCK)))
        indices = ((starts[:, :, None]+np.arange(BLOCK)) % count).reshape(DRAWS, -1)[:, :count]
        samples = totals[indices].sum(axis=1)
        selected = samples[samples[:, 0] > 0]
        valid_count = len(selected)
        if valid_count >= .95*DRAWS:
            bounds = np.quantile(selected[:, 1:]/selected[:, :1], [.025, .975], axis=0).T.tolist()
    intent = INTENT.get(doc.get('focus', {}).get('measure'), 'mae')
    rows = [dict(metric=key, label=label, unit=unit, change=float(totals[:, index+1].sum()/hits) if hits else None,
                 range=bounds[index]) for index, (key, label, unit) in enumerate(METRICS) if all_metrics or index < 3 or key == intent]
    return dict(pair=[first, second], horizon=horizon, pairs=int(hits), dates=int(dates), occupied_weeks=weeks,
                draws=DRAWS, valid_draws=valid_count, block_days=BLOCK, rows=rows)


def assessment(row):
    bounds = row['range']
    if bounds is None:
        return '사례 부족'
    low, high = bounds
    if low <= 0 <= high:
        return '0을 포함'
    if row['metric'] in ('bias', 'underprediction', 'overprediction'):
        return '첫 방법 값이 큼' if low > 0 else '첫 방법 값이 작음'
    first = low > 0 if row['metric'] == 'coverage' else high < 0
    return '첫 방법 우세' if first else '둘째 방법 우세'


def _number(value, unit):
    if value is None:
        return '해당 관측 없음'
    return f'{value:+.2f} {unit}'


def table(report):
    return [{'지표': row['label'], '첫 방법 − 둘째': _number(row['change'], row['unit']),
             '95% 차이 범위': (' ~ '.join(_number(value, row['unit']) for value in row['range'])
                            if row['range'] else '사례 부족'), '판단': assessment(row)} for row in report['rows']]


def summarize(report, measure):
    if not report['pairs']:
        return '선택한 관측 조건에 해당한 사례가 없습니다.'
    key = INTENT.get(measure, 'mae')
    row = next(item for item in report['rows'] if item['metric'] == key)
    a, b = (METHODS[name].split('·')[0] for name in report['pair'])
    context = f'{a} − {b}의 {row["label"]} 차이는 {_number(row["change"], row["unit"])}입니다.'
    if row['range'] is None:
        return f'{context} 관측 {report["dates"]}일로 차이 범위를 판단할 근거가 부족합니다.'
    low, high = (_number(value, row['unit']) for value in row['range'])
    conclusion = '0을 포함해 이 기간에서 우열을 확정하기 어렵습니다.' if assessment(row) == '0을 포함' else f'이 기간에서는 {assessment(row)}로 나타났습니다.'
    return f'{context} 95% 차이 범위는 {low} ~ {high}입니다. {conclusion}'
