"""Compare operating pauses known before booking with the scheduled notices."""
from .forecast_pause_review import OUTCOME


REGULAR = '기존 일정'
EARLY = '예약 전 공지'
DATED = '지정일 공지'
SIDES = {'regular': REGULAR, 'early': EARLY, 'dated': DATED}


def matches_day(group, day):
    return day in (group['dated']['day'], group['dated'].get('cancelled_on'), group['dated'].get('refund_credit_day'))


def build(notices, regular, early, dated):
    records = {REGULAR: regular, EARLY: early, DATED: dated}
    stats = {}
    balances = {}
    by_notice = {(item.action, item.announced, item.start, item.end): dict(notice=item, cancelled=0, retained=0)
                 for item in notices}
    for method, record in records.items():
        stats[method] = {key: record[key] for key in ('high', 'ordinary', 'spent_krw')}
        for row in record['balances']:
            balances.setdefault(row['date'], {})[method] = row
        if 'intervals' in record:
            stats[method]['minimum'] = record['intervals'][0][0] if record['intervals'] else None
    rows, cancelled = [], []
    for old, before, after in zip(*(value['rows'] for value in records.values()), strict=True):
        identity = ('day', 'action', 'as_of', 'observed_high')
        if any(before[key] != after[key] or old[key] != after[key] for key in identity):
            raise ValueError('공지 비교에 같은 시행일·조치·예보와 관측이 필요합니다.')
        if after.get('notice_day') or any(before.get(key) != after.get(key) for key in OUTCOME):
            rows.append(dict(regular=old, early=before, dated=after))
        if after['status'] == 'notice_cancelled':
            cancelled.append(after)
            scope = (after['action'], after['notice_day'], after['notice_start'], after['notice_end'])
            by_notice[scope]['cancelled'] += 1
            by_notice[scope]['retained'] += after['spent_krw']
    return dict(notices=notices, notice_breakdown=tuple(by_notice.values()), stats=stats, rows=rows, balances=balances, runs=records,
                dated_rows=dated['rows'],
                cancelled=len(cancelled),
                retained=sum(row['spent_krw'] for row in cancelled),
                credited=sum(row.get('refund_credited_krw', 0) for row in cancelled),
                pending=sum(row['refund_krw'] - row.get('refund_credited_krw', 0) for row in cancelled))
