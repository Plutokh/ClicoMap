"""Recognize calendar-day refund timing without treating it as a refund amount."""
import re

from .forecast_replay_actions import ACTION_PATTERN


_PREFIX = re.compile(r'^(?:그럼\s+|그러면\s+|추가로\s+)')
_PARTICLE = re.compile(r'^\s*(?:은|는|의|을|를)?\s*')
_BASE = r'(?:(?:취소(?:일)?|시행일)(?:로부터|부터|\s*후)?\s*)?'
_SUBJECT = r'(?:예약금\s*)?환급(?:금|액)?(?:은|는|이|을)?\s*(?:입금(?:일|은)?\s*)?'
_TIME = r'(?P<time>당일|즉시|바로|하루|이틀|사흘|나흘|[0-9]{1,3}\s*일)'
_WHEN = r'(?:\s*(?:뒤|후)(?:에|로)?)?'
_END = (r'(?:\s*(?:들어와|들어오면|들어오는\s*조건|입금(?:으로|해\s*줘|되면)?|'
        r'환급(?:해\s*줘|받으면)?|지급(?:해\s*줘|되면)?|로|으로))?'
        r'(?:\s*(?:(?:비교|계산|반영)(?:해\s*줘(?:요)?)?|바꿔(?:\s*줘(?:요)?)?))?[.?!。！？]?')
_AFTER = re.compile(rf'{_SUBJECT}{_BASE}{_TIME}{_WHEN}{_END}')
_BEFORE = re.compile(rf'{_BASE}{_TIME}{_WHEN}\s*{_SUBJECT}(?:해\s*줘(?:요)?)?{_END}')
_UNITS = {'당일': 0, '즉시': 0, '바로': 0, '하루': 1, '이틀': 2, '사흘': 3, '나흘': 4}
_HINT = re.compile(r'당일|즉시|바로|(?:하루|이틀|사흘|나흘|[0-9]+\s*(?:영업)?\s*일|[0-9]+\s*주)\s*(?:뒤|후)|영업일')


def requested(text):
    query = _PREFIX.sub('', text.strip())
    action = ACTION_PATTERN.match(query)
    tail = _PARTICLE.sub('', query[action.end():]) if action else query
    if '환급' not in tail or not _HINT.search(tail):
        return None
    if not (match := _AFTER.fullmatch(tail) or _BEFORE.fullmatch(tail)):
        return None, '환급 입금일을 취소 당일 또는 취소 후 1~30일의 달력일로 알려주세요.'
    when = re.sub(r'\s+', '', match['time'])
    days = _UNITS[when] if when in _UNITS else int(when[:-1])
    if not 0 <= days <= 30:
        return None, '환급 입금일은 취소 당일 또는 취소 후 1~30일의 달력일로 지정해 주세요.'
    return {action.lastgroup if action else 'all': days}, None
