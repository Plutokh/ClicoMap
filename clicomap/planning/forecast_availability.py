"""Compare supplied publication and receipt times on a common clock."""

from datetime import date, datetime, time, timedelta, timezone


KST = timezone(timedelta(hours=9), 'KST')
TIME_LABELS = {'issued_at': '예보 발표', 'preliminary_at': '잠정 관측 입수', 'final_at': '확정 관측 입수',
               'received_at': '관측 입수 · 상태 미지정'}


def instant(value):
    point=datetime.fromisoformat(value)
    if point.utcoffset() is None or point.second or point.microsecond or not 2000<=point.year<2100:
        raise ValueError('시각은 2000년 이후의 날짜와 시·분 및 시간대로 확인해 주세요.')
    return point.astimezone(KST)


def show_time(value):
    return instant(value).strftime('%Y-%m-%d %H:%M KST')


def assess(fields):
    times={key:instant(item['at']) for key,item in fields.get('times',{}).items()}
    if times.keys()-TIME_LABELS.keys():
        raise ValueError('발표·잠정 입수·확정 입수 중 해당 시각을 확인해 주세요.')
    if 'preliminary_at' in times and 'final_at' in times and times['preliminary_at']>times['final_at']:
        raise ValueError('같은 측정값의 최초 잠정·확정 입수 시각을 다시 확인해 주세요. 잠정 입수가 확정 입수보다 늦습니다.')
    issue=times.get('issued_at')
    day=date.fromisoformat(fields['observation_date']) if fields.get('observation_date') else None
    end=datetime.combine(day+timedelta(days=1),time(),KST) if day else None
    before_end=issue<end if issue is not None and end is not None else None
    rows=[]
    for key in ('preliminary_at','final_at','received_at'):
        available=times.get(key)
        if issue is None or available is None:
            continue
        lag=int((available-issue).total_seconds()//60)
        rows.append(dict(key=key,minutes=lag,available_by_issue=lag<=0,
                         before_observation_end=available<end if end is not None else None))
    return dict(comparisons=rows,observation_end=end.isoformat() if end else None,
                issue_before_observation_end=before_end,actual_use_verified=False)
