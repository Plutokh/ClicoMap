"""Read-only official event scope and descriptive observed before/during/after windows."""
from pathlib import Path
from datetime import date
import json
import pandas as pd

CATALOG = Path(__file__).resolve().parents[1] / 'data' / 'static' / 'emergency_events.json'


def quality_checked_observations(frame):
    """Retain calendar gaps, exclude interpolated/unqualified observations in a copy."""
    required = {'pm25', 'quality_flag', 'is_real', 'is_interpolated'}
    if not required <= set(frame):
        raise ValueError('관측의 유효성·보간 여부를 확인할 자료가 필요합니다.')
    result = frame.copy(deep=True)
    valid = result.quality_flag.eq('observed') & result.is_real.eq(True) & result.is_interpolated.eq(False)
    result.loc[~valid, 'pm25'] = None
    return result


def load_catalog():
    value = json.loads(CATALOG.read_text(encoding='utf-8'))
    if value.get('version') != 1 or not isinstance(value.get('events'), list):
        raise ValueError('과거 조치 목록의 버전을 확인하세요.')
    ids = []
    for row in value['events']:
        ids.append(row['id'])
        if date.fromisoformat(row['date']).isoformat() != row['date']:
            raise ValueError('과거 조치의 날짜를 확인하세요.')
        if not 0 <= row['start_hour'] < row['end_hour'] <= 24:
            raise ValueError('과거 조치의 운영 시간을 확인하세요.')
    if len(set(ids)) != len(ids):
        raise ValueError('과거 공고가 중복되었습니다.')
    return value


def events_for_region(catalog, region):
    return [row for row in catalog['events'] if str(region)[:2] in row['sido_prefixes']]


def event_window(history, event):
    daily = history['daily'].copy(deep=True)
    when = pd.Timestamp(event['date'])
    calendar = pd.date_range(when - pd.Timedelta(days=7), when + pd.Timedelta(days=7))
    window = daily.set_index('date').reindex(calendar).rename_axis('date').reset_index()
    window['relative_day'] = (window.date - when).dt.days
    summary = []
    for label, left, right in [('직전 3일', -3, -1), ('시행일', 0, 0), ('직후 3일', 1, 3)]:
        rows = window.loc[window.relative_day.between(left, right)]
        valid = rows.pm25.dropna()
        summary.append(dict(period=label, valid_days=len(valid), expected_days=right-left+1,
                            pm25_mean=float(valid.mean()) if len(valid) == right-left+1 else None))
    before, after = summary[0]['pm25_mean'], summary[2]['pm25_mean']
    difference = after - before if before is not None and after is not None else None
    return dict(window=window, summary=summary, difference_after_minus_before=difference,
                interpretation='observed_change_not_causal_policy_effect', event=event)
