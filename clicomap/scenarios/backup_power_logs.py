"""Aggregate provided generator events by calendar year and stated purpose."""

from datetime import date
from decimal import Decimal
from math import fsum, isfinite


PURPOSES = {
    'test':'시험운전','outage':'실제 정전','other':'기타 운전','unknown':'목적 미확인',
}


def _day(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError('일지 날짜는 실제 달력의 YYYY-MM-DD로 입력해 주세요.') from None


def clock(value):
    return f'{value//60:02d}:{value%60:02d}'


def event_id(row):
    return row['date'],row['start'],row['end']


def event_text(row):
    text = f"일지 {row['date']} {clock(row['start'])}–{clock(row['end'])} {PURPOSES[row['purpose']]}:"
    values = [f"경유 {Decimal(str(row['fuel'])):f}L" if 'fuel' in row else '경유 미기록']
    if 'generation' in row:
        values.append(f"발전량 {Decimal(str(row['generation'])):f}kWh")
    return text+' '+', '.join(values)


def assess(fields):
    events = fields.get('events',[])
    if not isinstance(events,list) or len(events)>366:
        raise ValueError('한 분석의 운전일지는 최대 366건까지 입력할 수 있습니다.')
    required = {'date','start','end','purpose'}
    if any(not isinstance(row,dict) or not required<=row.keys() for row in events):
        raise ValueError('운전일지의 날짜, 시작·종료 시각과 목적을 각각 입력해 주세요.')
    rows = sorted(events,key=event_id)
    last_end = {}
    grouped = {}
    for row in rows:
        if set(row)-{'date','start','end','purpose','fuel','generation'} or row.get('purpose') not in PURPOSES:
            raise ValueError('같은 설비의 운전일지에 날짜, 시작·종료 시각, 운전 목적을 알려주세요.')
        day = _day(row['date'])
        start,end = row['start'],row['end']
        if type(start) is not int or type(end) is not int or not 0<=start<end<=1440:
            raise ValueError('하루 안에서 시작·종료 시각을 확인해 주세요. 자정을 넘는 운전은 날짜별로 나눠 주세요.')
        if last_end.get(day,0)>start:
            raise ValueError('같은 날 일지의 시각이 겹칩니다. 시험·정전의 연료가 중복 집계되지 않도록 서로 겹치지 않는 구간을 입력해 주세요.')
        last_end[day] = end
        for key,label in (('fuel','경유(L)'),('generation','발전량(kWh)')):
            if key in row:
                value = row[key]
                if type(value) not in (int,float) or not isfinite(value) or not 0<=value<=1e8:
                    raise ValueError(f'일지 {label}의 값과 단위를 확인해 주세요.')
        grouped.setdefault(str(day.year),{}).setdefault(row['purpose'],[]).append(row)

    def summary(items):
        record = dict(count=len(items),minutes=sum(row['end']-row['start'] for row in items),
                      fuel_missing=sum('fuel' not in row for row in items))
        if not record['fuel_missing']:
            record['fuel'] = fsum(row['fuel'] for row in items)
        if all('generation' in row for row in items):
            record['generation'] = fsum(row['generation'] for row in items)
            if record['generation']>0 and 'fuel' in record:
                record['burn'] = record['fuel']/record['generation']
        return record

    years = {year:{purpose:summary(items) for purpose,items in purposes.items()} for year,purposes in grouped.items()}
    selected = fields.get('event_year')
    if selected is None and len(years)==1:
        selected = next(iter(years))
    log = dict(rows=rows,years=years,selected=selected)
    if year:=fields.get('baseline_log_year'):
        categories = years.get(year,{})
        testing = categories.get('test',{})
        if 'fuel' not in testing or 'unknown' in categories:
            log['baseline_problem'] = f'{year}년 전체 시험운전을 기준에 적용하려면 시험운전 연료가 모두 있어야 하고 목적 미확인 기록을 먼저 분류해야 합니다.'
        else:
            log['baseline'] = dict(year=year,fuel=testing['fuel'],count=testing['count'])
    return log
