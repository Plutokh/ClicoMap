"""Retrospective threshold decisions. Interval bounds are not probabilities."""
from copy import deepcopy
from datetime import timedelta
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


RESPONSE_ACTIONS = {'traffic': '차량 운행제한', 'industry': '사업장 가동조정',
                    'water': '도로 살수', 'transit': '대중교통 증편'}
RESPONSE_RULES = {'point': '점예측', 'upper': '예측 상한', 'lower': '예측 하한'}


def validate_replay(request):
    fields={'action','budget_krw','daily_cost_krw','rules'}
    if (not isinstance(request,dict) or set(request)-{'models'}!=fields or
            not isinstance(request['action'],str) or request['action'] not in RESPONSE_ACTIONS):
        raise ValueError('한 가지 대응 조치와 비교할 경보 기준을 확인하세요.')
    for field in ('budget_krw','daily_cost_krw'):
        if type(request[field]) is not int or not 0<=request[field]<=10**14:
            raise ValueError('예산과 하루 비용은 0원 이상의 정수 원 단위로 알려주세요.')
    rules=request['rules']
    if not isinstance(rules,list) or not rules or rules!=[rule for rule in RESPONSE_RULES if rule in rules]:
        raise ValueError('점예측·상한·하한 중 비교할 기준을 선택해 주세요.')
    if 'models' in request:
        from .regional_forecast_focus import METHODS
        models=request['models']
        if not isinstance(models,list) or not models or models!=[model for model in METHODS if model in models]:
            raise ValueError('비교할 보관 예측 방법을 확인해 주세요.')
    return deepcopy(request)


def replay_schedule(frame,event,request,rule):
    """Spend the common budget in calendar order. Score only after dispatch."""
    inputs=validate_replay(request)
    if rule not in inputs['rules']:
        raise ValueError('요청에 포함된 경보 기준을 사용해 주세요.')
    budget=inputs['budget_krw'];daily_cost=inputs['daily_cost_krw']
    ordered=frame.sort_values('date')
    actual,issued,_=flags(ordered,event,rule)
    max_days=budget//daily_cost if daily_cost else len(ordered)
    served=issued & (np.cumsum(issued)<=max_days)
    spend=np.cumsum(served)*daily_cost
    forecast_field={'point':'predicted','upper':'upper','lower':'lower'}[rule]
    daily=[]
    for i,row in enumerate(ordered.itertuples()):
        target=row.date.date()
        daily.append(dict(date=target.isoformat(),latest_observation_date=(target-timedelta(days=row.horizon)).isoformat(),
            forecast=float(getattr(row,forecast_field)),observed=float(row.observed),observed_event=bool(actual[i]),
            triggered=bool(issued[i]),responded=bool(served[i]),spent_krw=daily_cost if served[i] else 0,
            remaining_krw=budget-int(spend[i]),reason='responded' if served[i] else 'budget' if issued[i] else 'rule'))
    stats=dict(days=len(daily),trigger_days=int(issued.sum()),response_days=int(served.sum()),
        budget_blocked=int((issued & ~served).sum()),spent_krw=int(served.sum())*daily_cost,
        observed_events=int(actual.sum()),events_served=int((actual & served).sum()),
        events_missed_by_rule=int((actual & ~issued).sum()),events_missed_by_budget=int((actual & issued & ~served).sum()),
        non_events_served=int((~actual & served).sum()))
    return stats,daily
