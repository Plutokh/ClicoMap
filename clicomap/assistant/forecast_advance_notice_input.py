"""Read a notice date separately from the service dates it pauses."""
import re

from clicomap.planning.forecast_advance_commitment import PauseNotice

from . import forecast_replay_pause as pause
from .forecast_replay_actions import ACTION_PATTERN


_SUBJECT = rf'(?P<action>{ACTION_PATTERN.pattern})(?:은|는|을|를)?'
_STOP = rf'{pause._SPAN}\s*(?:(?:운영\s*)?중단(?:한다고|하기로|하고|해|하는)?|휴무(?:한다고|로)?)'
_NOTICE_WORD = r'(?:공지|통보)(?:하면|할\s*때|하고|해도|해|한다면|한\s*경우|하는\s*경우)?'
_NOTICE = rf'(?P<announcement>{pause._DATE})(?:에|은)?\s*{_NOTICE_WORD}'
_END = r'(?:\s*(?:어떨까(?:요)?|(?:비교|계산)(?:해\s*줘(?:요)?)?|줘(?:요)?))?[.?!。！？]?$'
_LEAD = r'^(?:(?:그럼|그러면|이번에는)\s+)?'
_JOINT = r'\s*[,，]?\s*'
_FORMS = tuple(re.compile(_LEAD + body + _END) for body in (
    rf'{_SUBJECT}\s*{_STOP}{_JOINT}{_NOTICE}',
    rf'{_NOTICE}{_JOINT}{_SUBJECT}\s*{_STOP}',
    rf'{_SUBJECT}\s*{_NOTICE}{_JOINT}{_STOP}',
))
_MISSING_DAY = re.compile(_LEAD + rf'{_SUBJECT}\s*{_STOP}{_JOINT}{_NOTICE_WORD}' + _END)
_SHORT_NOTICE = re.compile(_LEAD + _NOTICE + _END)
_DAY_REPLY = re.compile(rf'(?P<announcement>{pause._DATE})(?:에|이요|이에요)?[.?!。！？]?')
ASK_DAY = '중단 기간은 확인했습니다. 몇 월 며칠에 공지하는 것으로 계산할까요?'
GUIDE = ('공지일과 중단할 시행일을 각각 알려주세요. 예를 들어 '
         '“도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?”처럼 적을 수 있습니다.')


def requested(text, previous=None):
    text = text.strip()
    if previous:
        match = _SHORT_NOTICE.fullmatch(text)
        if match is None and not previous['announced']:
            match = _DAY_REPLY.fullmatch(text)
        if match:
            return {**previous, 'announced': match['announcement']}, None
    if not (re.search(r'공지|통보', text) and re.search(r'중단|휴무', text)):
        return None
    for pattern in _FORMS:
        if match := pattern.fullmatch(text):
            action = ACTION_PATTERN.fullmatch(match['action']).lastgroup
            return dict(action=action, first=match['first'], last=match['last'], announced=match['announcement']), None
    if match := _MISSING_DAY.fullmatch(text):
        action = ACTION_PATTERN.fullmatch(match['action']).lastgroup
        return dict(action=action, first=match['first'], last=match['last'], announced=None), ASK_DAY
    return None, GUIDE


def resolve(query, start, end):
    window = start, end
    first, last = pause.dates((query['first'], query['last']), window)
    announced, _ = pause.dates((query['announced'], None), window)
    if announced > first:
        raise ValueError('공지일이 중단 시작일보다 늦습니다. 공지일이나 중단 시작일을 확인해 주세요.')
    return PauseNotice(query['action'], first, last, announced)
