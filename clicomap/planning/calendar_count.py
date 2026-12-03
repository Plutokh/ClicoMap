"""Count dates in a policy calendar without requiring any effect assumptions."""

from calendar import monthrange
from datetime import date, timedelta

from .forecast_operating_days import DAY_NAMES


def count_days(start, *, end=None, days=None, months=None, weekdays, excluded=()):
    first = date.fromisoformat(start)
    if sum(value is not None for value in (end,days,months))!=1:
        raise ValueError('종료일, 달력 일수, 달력 개월 수 중 한 가지를 알려주세요.')
    if end is not None:
        last = date.fromisoformat(end)
    elif days is not None:
        if type(days) is not int or days<1:
            raise ValueError('달력 일수는 1일 이상의 정수로 알려주세요.')
        last = first+timedelta(days=days-1)
    else:
        if type(months) is not int or months<1:
            raise ValueError('달력 개월 수는 1개월 이상의 정수로 알려주세요.')
        year,month = divmod(first.year*12+first.month-1+months,12)
        month += 1
        last = date(year,month,min(first.day,monthrange(year,month)[1]))-timedelta(days=1)
    if last<first:
        raise ValueError('종료일은 시작일과 같거나 그 뒤여야 합니다. 시작일과 종료일을 확인해 주세요.')
    if not weekdays or any(type(day) is not int or not 0<=day<7 for day in weekdays) or len(set(weekdays))!=len(weekdays):
        raise ValueError('시행 요일을 지정해 주세요.')
    total = (last-first).days+1
    weeks,remainder = divmod(total,7)
    counts = [weeks+int((day-first.weekday())%7<remainder) for day in range(7)]
    excluded_dates = sorted(set(date.fromisoformat(day) for day in excluded))
    if any(day<first or day>last for day in excluded_dates):
        raise ValueError('제외일은 시작일과 종료일 사이의 날짜로 알려주세요.')
    removed = [sum(item.weekday()==day for item in excluded_dates) if day in weekdays else 0 for day in range(7)]
    included = [counts[day]-removed[day] if day in weekdays else 0 for day in range(7)]
    return dict(start=first.isoformat(),end=last.isoformat(),total=total,weeks=weeks,remainder=remainder,
                counts=counts,removed=removed,included=included,active=sum(included),
                excluded_days=[item.isoformat() for item in excluded_dates])


def weekday_label(days):
    if list(days)==list(range(7)):
        return '매일'
    if list(days)==list(range(5)):
        return '평일(월~금)'
    if list(days)==[5,6]:
        return '주말(토·일)'
    return '·'.join(DAY_NAMES[day] for day in days)+'요일'
