"""Canonical calendar-day availability for an archived policy response."""
from datetime import date


DAY_NAMES = ('월', '화', '수', '목', '금', '토', '일')


def _iso(value):
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except (ValueError, TypeError):
        pass
    raise ValueError('운영일은 실제 날짜를 연·월·일로 지정해 주세요.')


def _ranges(windows, start, end):
    if not isinstance(windows, list) or not 1 <= len(windows) <= 24:
        raise ValueError('운영 날짜 범위는 하나부터 24개까지 지정해 주세요.')
    checked = []
    for window in windows:
        if not isinstance(window, list) or len(window) != 2:
            raise ValueError('운영 기간마다 시작일과 종료일을 지정해 주세요.')
        first, last = map(_iso, window)
        if first > last or (start and first < start) or (end and last > end):
            raise ValueError('각 운영 기간의 시작일·종료일을 전체 비교 기간 안에서 지정해 주세요.')
        checked.append([first, last])
    checked.sort()
    if any(a[1] >= b[0] for a, b in zip(checked, checked[1:])):
        raise ValueError('운영 날짜 범위가 겹칩니다. 중복되는 날짜를 정리해 주세요.')
    return checked


def validate_operating_days(value, actions, *, start=None, end=None):
    if not isinstance(value, dict) or not value or not set(value) <= set(actions):
        raise ValueError('비교할 시행안에 포함된 조치의 운영일을 지정해 주세요.')
    result = {}
    for key, condition in sorted(value.items()):
        if not isinstance(condition, dict) or not condition or not set(condition) <= {'weekdays', 'windows', 'closed_windows'}:
            raise ValueError('운영 요일 또는 실제 날짜 범위를 지정해 주세요.')
        clean = {}
        if 'weekdays' in condition:
            days = condition['weekdays']
            if not isinstance(days,list) or not days or any(type(day) is not int or not 0 <= day < 7 for day in days) or len(set(days)) != len(days):
                raise ValueError('운영할 요일을 중복 없이 지정해 주세요.')
            clean['weekdays'] = sorted(days)
        for key_name in ('windows', 'closed_windows'):
            if key_name in condition:
                clean[key_name] = _ranges(condition[key_name], start, end)
        result[key] = clean
    return result


def _ordinals(windows):
    return [(date.fromisoformat(first).toordinal(), date.fromisoformat(last).toordinal()) for first, last in windows]


def revise_pauses(previous, pauses, resumes):
    """Apply disjoint pause and resume requests without altering the normal calendar."""
    saved, added, resumed = map(_ordinals, (previous, pauses, resumes))

    def overlaps(first, last, spans):
        return any(a <= last and first <= b for a, b in spans)

    if any(overlaps(first, last, added) for first, last in resumed):
        raise ValueError('같은 날짜에 운영 중단과 해제가 함께 들어 있습니다. 어느 쪽을 적용할지 알려주세요.')
    if any(not overlaps(first, last, saved) for first, last in resumed):
        raise ValueError('그 기간에 해제할 운영 중단 일정이 없습니다. 중단이 지정된 날짜를 알려주세요.')

    merged = []
    for first, last in sorted(saved + added):
        if merged and first <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(last, merged[-1][1]))
        else:
            merged.append((first, last))
    for start, end in resumed:
        kept = []
        for first, last in merged:
            if last < start or end < first:
                kept.append((first, last))
            else:
                if first < start:
                    kept.append((first, start-1))
                if end < last:
                    kept.append((end+1, last))
        merged = kept
    return [[date.fromordinal(first).isoformat(), date.fromordinal(last).isoformat()] for first, last in merged]


def is_open(condition, target):
    if 'weekdays' in condition and target.weekday() not in condition['weekdays']:
        return False
    if 'windows' in condition or 'closed_windows' in condition:
        day = target.isoformat()
        if 'windows' in condition and not any(first <= day <= last for first, last in condition['windows']):
            return False
        return not any(first <= day <= last for first, last in condition.get('closed_windows', ()))
    return True


def describe(condition):
    parts = []
    if 'weekdays' in condition:
        parts.append('·'.join(DAY_NAMES[day] for day in condition['weekdays'])+'요일')
    if 'windows' in condition:
        parts.append(', '.join(first if first==last else first+'~'+last for first,last in condition['windows']))
    if 'closed_windows' in condition:
        parts.append('중단 ' + ', '.join(first if first == last else f'{first}–{last}' for first, last in condition['closed_windows']))
    return ' / '.join(parts)
