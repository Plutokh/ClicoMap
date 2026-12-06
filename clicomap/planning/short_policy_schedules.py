"""Resolve each short policy's operating dates inside one comparison interval."""
from datetime import date, timedelta

from .calendar_count import count_days
from .integrated_policy import DATED_DAY_LIMIT


FIELD = 'short_policy_schedules'


def resolve(start, days, rules, names):
    if type(days) is not int or not 1<=days<=DATED_DAY_LIMIT:
        raise ValueError(f'공통 평가 기간은 1~{DATED_DAY_LIMIT}일로 알려주세요.')
    if not isinstance(rules,dict) or not names.keys()<=rules.keys():
        raise ValueError('각 비교 정책의 시행 조건을 알려주세요.')
    end=(date.fromisoformat(start)+timedelta(days=days-1)).isoformat()
    schedules={}
    for key,name in names.items():
        rule=rules[key]
        if not isinstance(rule,dict) or set(rule)-{'start','end','weekdays','excluded'} or not {'weekdays','excluded'}<=set(rule):
            raise ValueError(f'{name}의 시행 기간과 요일을 확인해 주세요.')
        first,last=rule.get('start',start),rule.get('end',end)
        if not start<=first<=last<=end:
            raise ValueError(f'{name}의 개별 시행 시작일·종료일을 공통 평가 기간 {start}~{end} 안으로 지정해 주세요.')
        try:
            if any(date.fromisoformat(value).isoformat()!=value for value in (first,last,*rule['excluded'])):
                raise ValueError('날짜는 연·월·일로 알려주세요.')
            counted=count_days(first,end=last,weekdays=rule['weekdays'],excluded=rule['excluded'])
        except ValueError as error:
            raise ValueError(f'{name} · {error}') from None
        if not counted['active']:
            raise ValueError(f'{name}에 시행일이 없어요. 이 정책의 요일이나 제외일을 바꾸거나 비교에서 빼 주세요.')
        beginning=date.fromisoformat(first)
        exceptions=set(rule['excluded'])
        dates=[day.isoformat() for offset in range(counted['total'])
               if (day:=beginning+timedelta(days=offset)).weekday() in rule['weekdays'] and day.isoformat() not in exceptions]
        schedules[key]=dict(counted,active_dates=dates,weekdays=rule['weekdays'])
    return schedules


def install(request,rules):
    names={row['id']:row['name'] for row in request['candidates'] if row['id']!='baseline'}
    schedules=resolve(request['start'],request['days'],rules,names)
    request['schedule_version']='explicit_active_dates_v1'
    for row in request['candidates']:
        if row['id'] in schedules:
            dates=schedules[row['id']]['active_dates']
        else:
            start=date.fromisoformat(request['start'])
            dates=[(start+timedelta(days=i)).isoformat() for i in range(request['days'])]
        row.update(active_dates=dates,active_days=len(dates))
    return schedules
