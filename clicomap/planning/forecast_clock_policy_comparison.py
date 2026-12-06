"""Audit paired replay days and plan metrics for two known observation clocks."""
from collections import defaultdict
from datetime import date,timedelta

from clicomap.planning.forecast_replay_changes import scenario_key


CLOCKS = (1,2)
REPLAY_FIELDS = ('events_served','non_events_served','spent_krw')


def _scenarios(replay):
    result = {}
    for row in replay['scenarios']:
        key = scenario_key(row)
        if key in result:
            raise ValueError('같은 예보·경보·시행안의 요약이 중복됐습니다.')
        result[key]=row
    return result


def _ledger(replay, horizon):
    result = defaultdict(dict)
    for row in replay['daily']:
        key,day = scenario_key(row),row['date']
        if day in result[key]:
            raise ValueError('같은 시행안에 날짜가 중복됐습니다.')
        if date.fromisoformat(day)-timedelta(days=horizon)!=date.fromisoformat(row['latest_observation_date']):
            raise ValueError('표시된 최종 관측일과 자료 시점이 다릅니다.')
        result[key][day]=row
    return result


def compare(replays):
    """Both replays must share every policy input, method, rule, and observed day."""
    if set(replays)!=set(CLOCKS) or replays[1]['request']!=replays[2]['request']:
        raise ValueError('같은 운영일·예산·조치·경보·예보 방법으로 자료 시점을 비교해 주세요.')
    first,second=(_scenarios(replays[h]) for h in CLOCKS)
    ledgers=(_ledger(replays[h],h) for h in CLOCKS)
    current,delayed=ledgers
    if not first or not (first.keys()==second.keys()==current.keys()==delayed.keys()):
        raise ValueError('두 자료 시점에 공통 시행안과 예보 방법이 필요합니다.')
    groups=[]
    for key,left in first.items():
        right=second[key]
        first_daily,second_daily=current[key],delayed[key]
        counts=(left['days'],left['observed_events'])
        if counts!=(right['days'],right['observed_events']) or len(first_daily)!=counts[0] or first_daily.keys()!=second_daily.keys():
            raise ValueError('자료 시점별 관측 날짜가 서로 다릅니다.')
        changes=[]
        for day,row in sorted(first_daily.items()):
            other=second_daily[day]
            if (row['observed'],row['observed_event'])!=(other['observed'],other['observed_event']):
                raise ValueError('같은 날짜의 관측 농도와 채점 조건이 일치하지 않습니다.')
            prior,now = (dict(response=item['responded'],reason=item['reason'],forecast=item['forecast'],
                actions=sorted(key for key,status in item.get('actions',{}).items() if status=='responded'))
                for item in (row,other))
            if (prior['response'],prior['actions'])!=(now['response'],now['actions']):
                changes.append(dict(date=day,event=row['observed_event'],observed=row['observed'],
                    before=prior,delayed=now))
        gained=sum(d['event'] and not d['before']['response'] and d['delayed']['response'] for d in changes)
        lost=sum(d['event'] and d['before']['response'] and not d['delayed']['response'] for d in changes)
        if gained-lost!=right['events_served']-left['events_served']:
            raise ValueError('일별 결과와 자료 시점별 대응일 차이가 다릅니다.')
        groups.append(dict(model=key[0],rule=key[1],plan=key[2],observed=counts[1],days=counts[0],
            before={field:left[field] for field in REPLAY_FIELDS},delayed={field:right[field] for field in REPLAY_FIELDS},
            gained=gained,lost=lost,changes=changes))
    return groups
