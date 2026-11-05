"""Retrospective threshold decisions. Interval bounds are not probabilities."""
from copy import deepcopy
import math
import re

import numpy as np

DEFAULT = dict(event='absolute', threshold=35., operator='gt', rule='point', view='summary', basis='default')
REQUEST = r'미탐|오탐|놓쳤|놓친|놓치|경보|재현율|적중률|포착률'


def recognizes(text): return bool(re.search(REQUEST, text))


def validate(value):
    if not isinstance(value, dict) or set(value) != set(DEFAULT): raise ValueError('경보 조건의 형식을 확인하세요.')
    f = deepcopy(value)
    if (f['event'] not in ('absolute', 'P80') or f['operator'] not in ('gt', 'ge', 'lt', 'le')
            or f['rule'] not in ('point', 'upper', 'lower') or f['view'] not in ('summary', 'misses', 'false_alarms')
            or f['basis'] not in ('default', 'condition')): raise ValueError('지원하는 관측·경보·보기 조건을 확인하세요.')
    if f['event'] == 'P80':
        if f['threshold'] is not None: raise ValueError('P80 경보에 절대 농도를 섞지 않습니다.')
    elif type(f['threshold']) not in (int, float) or not math.isfinite(f['threshold']) or not 0 <= f['threshold'] <= 1000:
        raise ValueError('경보 농도는0~1000µg/m³의 유한한 값이어야 합니다.')
    else: f['threshold'] = float(f['threshold'])
    return f


def label(value):
    f = validate(value)
    threshold = '지역별 과거P80' if f['event'] == 'P80' else f"{f['threshold']:g}µg/m³"
    direction = {'gt': '초과', 'ge': '이상', 'lt': '미만', 'le': '이하'}[f['operator']]
    return threshold+' '+direction


def interpret(text, previous=None, *, focus=None, criteria_stated=False):
    f = validate(previous) if previous else deepcopy(DEFAULT); stated = False; issue = None
    if criteria_stated and focus and focus['subset'] != 'all':
        f.update(event='P80' if focus['subset'] == 'P80' else 'absolute', threshold=focus['threshold'], operator=focus['operator'], basis='condition')
    if re.search(r'경보\s*기준\s*초기화', text): f = deepcopy(DEFAULT); stated = True
    named = [rule for rule, pattern in [('point', r'점\s*예측'), ('upper', r'상한'), ('lower', r'하한')] if re.search(pattern, text)]
    if len(named) == 1:
        f['rule'] = named[0]; stated = True
    elif len(named) > 1 and not re.search(r'비교|모두', text): issue = '경보로 삼을 점예측·상한·하한 중 하나를 알려주세요.'
    if re.search(r'오탐\s*(?:날짜|날|일자)|잘못\s*경보', text): f['view'] = 'false_alarms'; stated = True
    elif re.search(r'놓친\s*(?:날짜|날|일자)|미탐\s*(?:날짜|날|일자)', text): f['view'] = 'misses'; stated = True
    elif recognizes(text): f['view'] = 'summary'
    if re.search(r'확률', text) and not re.search(r'확률\s*(?:대신|말고|아닌)', text):
        issue = '예측범위의 상한은 고농도 확률이 아닙니다. 검증된 초과확률 원장이 없어 확률 경보로 계산하지 않습니다. 점예측·상한·하한 중 비교할 규칙을 알려주세요.'; stated = False
    if len(named) == 1 and re.search(r'(?:상한|하한|점\s*예측).{0,8}(?:말고|아니|제외|않)', text):
        issue = '부정 표현의 경보 규칙을 확인해 주세요. 사용할 점예측·상한·하한을 직접 알려주세요.'; stated = False
    return validate(f), stated, issue


def flags(frame, value, rule=None):
    f = validate(value)
    threshold = frame.training_p80.to_numpy(float) if f['event'] == 'P80' else f['threshold']
    compare = {'gt': np.greater, 'ge': np.greater_equal, 'lt': np.less, 'le': np.less_equal}[f['operator']]
    actual = compare(frame.observed.to_numpy(float), threshold)
    previous = compare(frame.previous.to_numpy(float), threshold)
    field = {'point': 'predicted', 'upper': 'upper', 'lower': 'lower'}[rule or f['rule']]
    issued = compare(frame[field].to_numpy(float), threshold)
    return actual, issued, actual & ~previous


def score(frame, value, rule=None):
    actual, issued, onset = flags(frame, value, rule)
    tp = int((actual & issued).sum()); fn = int((actual & ~issued).sum())
    fp = int((~actual & issued).sum()); tn = int((~actual & ~issued).sum())
    return dict(n=len(frame), dates=int(frame.date.nunique()), tp=tp, fn=fn, fp=fp, tn=tn,
        events=tp+fn, issued=tp+fp, event_dates=int(frame.loc[actual, 'date'].nunique()),
        recall=tp/(tp+fn) if tp+fn else None, precision=tp/(tp+fp) if tp+fp else None,
        false_positive_rate=fp/(fp+tn) if fp+tn else None, onset_n=int(onset.sum()),
        onset_dates=int(frame.loc[onset, 'date'].nunique()), onset_misses=int((onset & ~issued).sum()))
