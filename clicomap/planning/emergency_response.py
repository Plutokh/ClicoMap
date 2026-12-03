"""Compare two response schedules and distinguish official notices from modeled dispatch."""
from datetime import date
from math import isfinite

import pandas as pd

from .forecast_decision import DEFAULT, RESPONSE_ACTIONS, replay_portfolio, replay_schedule, validate


ACTIONS = ('traffic', 'industry')
HISTORY = '2023년 1월 6~7일 실제 발령과 관측 보기'
THRESHOLD = '보관 점예측과 관측에 35㎍/㎥ 초과 기준 적용'
PRIORITIES = {key: RESPONSE_ACTIONS[key]+' 우선' for key in ACTIONS}
NOTICE = (
    {'date':'2023-01-06','posted':'2023-01-05','traffic':'대상 5등급 차량 제한 공고',
     'public_fleet':'코로나19 위기경보로 미시행','industry':'대상 사업장 가동시간 조정 공고',
     'url':'https://www.airkorea.or.kr/eng/board/1/753/?pMENU_NO=143',
     'sha256':'95be834ae6887230574ac4f04ebcd2fcbf07e2131fa0a284505142e7e8a6cc06'},
    {'date':'2023-01-07','posted':'2023-01-06','traffic':'휴일 차량 제한 미시행',
     'public_fleet':'휴일 2부제 미시행','industry':'대상 사업장 가동시간 조정 공고',
     'url':'https://www.airkorea.or.kr/eng/board/1/755/?pMENU_NO=143',
     'sha256':'00fe2a81ae6a029d8dec9bf6ee3d018bb2777b3e994d3d87d965c1202849dbcf'},
)
OBS_URL = 'https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'


def period_days(window):
    start,end = map(date.fromisoformat, window)
    if not 1 <= (end-start).days+1 <= 366:
        raise ValueError('비교 기간을 1~366일의 연속 기간으로 알려주세요.')
    return pd.date_range(start,end)


def plan(fields):
    costs = fields.get('costs',{})
    budget = fields.get('budget')
    for value in costs.values():
        if type(value) is not int or not 1 <= value <= 10**12:
            raise ValueError('각 조치의 하루 비용은 1원 이상 1조 원 이하로 알려주세요.')
    if budget is not None and (type(budget) is not int or not 0 <= budget <= 10**12):
        raise ValueError('총예산은 0원 이상 1조 원 이하의 원 단위로 알려주세요.')
    if budget is None or not all(key in costs for key in ACTIONS):
        return None
    day_cost = sum(costs[key] for key in ACTIONS)
    days, remaining = divmod(budget, day_cost)
    return dict(day_cost=day_cost,days=days,remaining=remaining,spent=days*day_cost)


def _spending(stats, rows):
    for row in rows:
        status = '적중' if row['observed_event'] and row['triggered'] else (
            '미탐' if row['observed_event'] else '오탐' if row['triggered'] else '정상')
        row['classification'] = status
    counts = {status: sum(row['classification']==status for row in rows) for status in ('적중','미탐','오탐','정상')}
    spending = {status: sum(row['spent_krw'] for row in rows if row['classification']==status) for status in counts}
    return dict(spent=stats['spent_krw'], response_days=stats['response_days'], high=stats['observed_events'],
                unserved=stats['observed_events']-stats['events_served'], counts=counts, spending=spending)


def compare(fields, evidence, fixed):
    frame = pd.DataFrame(evidence['rows'])
    frame['date'] = pd.to_datetime(frame.date)
    expected = period_days(fields['window'])
    if not pd.DatetimeIndex(frame.date).equals(expected):
        raise ValueError('선택 기간에 보관 예측·관측이 빠진 날이 있습니다. 빠진 날을 미탐이나 미대응으로 집계할 수 없습니다.')
    if not all(isfinite(x) and x>=0 for key in ('observed','predicted','previous') for x in frame[key]):
        raise ValueError('예측·관측 농도의 유효 범위를 확인해 주세요.')
    event = validate(dict(DEFAULT,**fields['criterion']))
    anchor = fields['priority']
    actions = [dict(action=key,daily_cost_krw=fields['costs'][key],trigger=None)
               for key in (anchor,next(key for key in ACTIONS if key!=anchor))]
    budget = fields['budget']
    paired_stats, paired_daily = replay_schedule(frame,event,dict(action='traffic',daily_cost_krw=fixed['day_cost'],
                                                                  budget_krw=budget,rules=['point']),'point')
    for row in paired_daily:
        row['actions'] = dict.fromkeys(ACTIONS,row['reason'])
    single_stats, single_daily = replay_portfolio(frame,event,budget,'point',actions,'exclusive')
    return {key:dict(stats=_spending(stats, rows),days=rows) for key,stats,rows in (
        ('paired',paired_stats,paired_daily),('single',single_stats,single_daily))}
