"""Read a notice date separately from the service dates it pauses."""
import re

from clicomap.planning.forecast_advance_commitment import MAX_NOTICES, PauseNotice
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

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
_ACTOR_REPLY = re.compile(_LEAD + rf'{_SUBJECT}\s*(?:공지|통보)(?:일|날짜)?(?:은|는|를|을)?\s*'
                          rf'(?P<announcement>{pause._DATE})(?:로|으로|에)?\s*(?:바꿔\s*줘|정해\s*줘|변경해\s*줘)?[.?!。！？]?$')
_ADD = re.compile(r'^(?:(?:그럼|그러면)\s+)?(?:그리고|추가로|또)\s+')
_BREAKS = re.compile(r'\s*[;\n]+\s*|[.!?。！？]\s+|\s*[,，]?\s*(?:그리고|추가로|또)\s+')
ASK_DAY = '중단 기간은 확인했습니다. 몇 월 며칠에 공지하는 것으로 계산할까요?'
SUMMARY = '중단 공지 비교'
MODELS = '공지 조건에서 예보 비교'
_MODEL_COMPARE = re.compile(r'(?:(?:그럼|그러면)\s+)?(?:같은\s*|이\s*)?(?:중단\s*)?공지\s*조건(?:에서|으로)\s*'
                            r'(?:예보|모델)\s*(?:별(?:로)?\s*)?(?:결과(?:를)?\s*)?비교(?:해\s*줘(?:요)?)?[.?!]?')
GUIDE = ('공지일과 중단할 시행일을 각각 알려주세요. 예를 들어 '
         '“도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?”처럼 적을 수 있습니다.')
ASK_WHICH = '어느 중단 공지의 날짜를 바꿀까요? 조치 이름과 새 공지일을 함께 알려주세요.'


def queries(value):
    return [value] if isinstance(value, dict) else list(value or ())


def _pack(rows):
    return rows[0] if len(rows) == 1 else rows


def unique(rows):
    return [row for index, row in enumerate(rows) if row not in rows[:index]]


def missing_prompt(rows):
    missing = next((row for row in rows if row['announced'] is None), None)
    if missing is None:
        return None
    if len(rows) == 1:
        return ASK_DAY
    period = missing['first'] + ('~' + missing['last'] if missing['last'] else '')
    return f'{RESPONSE_ACTIONS[missing["action"]]}의 {period} 중단을 몇 월 며칠에 공지하는 것으로 계산할까요?'


def _clause(text):
    for pattern in _FORMS:
        if match := pattern.fullmatch(text.strip()):
            action = ACTION_PATTERN.fullmatch(match['action']).lastgroup
            return dict(action=action, first=match['first'], last=match['last'], announced=match['announcement'])
    if match := _MISSING_DAY.fullmatch(text.strip()):
        action = ACTION_PATTERN.fullmatch(match['action']).lastgroup
        return dict(action=action, first=match['first'], last=match['last'], announced=None)
    return None


def _clauses(text):
    if one := _clause(text):
        return [one]
    for parts in (_BREAKS.split(text), re.split(r'[,，]', text)):
        rows = [_clause(_ADD.sub('', piece.strip(), count=1)) for piece in parts if piece.strip()]
        if len(rows) > 1 and all(row is not None for row in rows):
            return rows
    return None


def _reply(text, prior):
    if not prior:
        return None
    if match := _ACTOR_REPLY.fullmatch(text):
        action = ACTION_PATTERN.fullmatch(match['action']).lastgroup
        eligible = [index for index, row in enumerate(prior) if row['action'] == action]
        pending = [index for index in eligible if prior[index]['announced'] is None]
        eligible = pending or eligible
        if len(eligible) != 1:
            return None, ASK_WHICH
        index, = eligible
    else:
        pending = next((index for index, row in enumerate(prior) if row['announced'] is None), None)
        match = _SHORT_NOTICE.fullmatch(text) or (_DAY_REPLY.fullmatch(text) if pending is not None else None)
        if match is None:
            return None
        if pending is None and len(prior) > 1:
            return None, ASK_WHICH
        index = 0 if pending is None else pending
    revised = list(prior)
    revised[index] = {**prior[index], 'announced': match['announcement']}
    return _pack(revised), missing_prompt(revised)


def requested(text, previous=None):
    text = text.strip()
    prior = queries(previous)
    if reply := _reply(text, prior):
        return reply
    if not (re.search(r'공지|통보', text) and re.search(r'중단|휴무', text)):
        return None
    append = _ADD.match(text)
    rows = _clauses(_ADD.sub('', text, count=1))
    if rows is None:
        return None, GUIDE
    combined = list(prior) + rows if append else rows
    combined = unique(combined)
    if len(combined) > MAX_NOTICES:
        return None, f'중단 공지는 한 번에 {MAX_NOTICES}건까지 비교할 수 있습니다.'
    return _pack(combined), missing_prompt(combined)


def compares_models(text):
    return bool(_MODEL_COMPARE.fullmatch(text))


def resolve(query, start, end):
    window = start, end
    rows = queries(query)
    if len(rows) > MAX_NOTICES:
        raise ValueError(f'중단 공지는 한 번에 {MAX_NOTICES}건까지 비교할 수 있습니다.')
    if issue := missing_prompt(rows):
        raise ValueError(issue)
    result = []
    for row in rows:
        action = row['action']
        try:
            first, last = pause.dates((row['first'], row['last']), window)
            announced, _ = pause.dates((row['announced'], None), window)
            if announced > first:
                raise ValueError('공지일이 중단 시작일보다 늦습니다. 공지일이나 중단 시작일을 확인해 주세요.')
        except ValueError as exc:
            name = RESPONSE_ACTIONS[action]
            raise ValueError(f'{name} · {exc}' if len(rows) > 1 else str(exc)) from None
        result.append(PauseNotice(action, first, last, announced))
    return tuple(result)
