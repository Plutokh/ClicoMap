"""Parse a dated pause or restoration of an action's normal calendar."""
import re

from .forecast_review_intake import period


_DATE = r'(?:20\d{2}-\d{2}-\d{2}|(?:20\d{2}\s*년\s*)?\d{1,2}\s*월\s*\d{1,2}\s*일)'
_SPAN = rf'(?P<first>{_DATE})(?:\s*(?:부터|~|∼|–|에서)\s*(?P<last>{_DATE}|\d{{1,2}}\s*일)\s*(?:까지)?)?'
_PARTICLE = re.compile(r'^\s*(?:은|는|을|를)?\s*')
_PAUSE = (r'쉬(?:어|고|게|는\s*조건으로)|휴무(?:로|하고|해)?|(?:운영\s*|시행\s*)?중단(?:하고|해)?|'
          r'(?:운영|시행)하지\s*말아|(?:운영\s*)?제외(?:하고|해)?|빼')
_RESUME = r'(?:휴무|(?:운영\s*)?중단)(?:를|을)?\s*(?:해제(?:해)?|취소(?:해)?)'
_COMMAND = re.compile(rf'{_SPAN}(?:\s*(?:에는|에|은|는|만))?\s*(?:(?P<resume>{_RESUME})|(?:{_PAUSE}))'
                      r'(?:\s*(?:다시\s*)?(?:비교|계산)(?:해)?)?(?:\s*(?:해\s*)?(?:줘(?:요)?|주세요))?'
                      r'\s*(?:그리고|하고|또)?')
_PREFIX_DATE = re.compile(rf'\s*(?:(?:그럼|그러면)\s+)?(?P<dates>{_SPAN})\s*[,，]?\s*')
_HINT = re.compile(r'휴무|쉬(?:어|고|게|는|지)|(?:운영|시행)\s*(?:중단|하지\s*말아)|(?:까지|일)\s*중단')
_EXCLUDE = re.compile(r'제외|빼')
_SHORT_DAY = re.compile(r'(\d{1,2})\s*일')
GUIDE = ('조치 이름과 중단하거나 해제할 날짜를 알려주세요. '
         '예를 들어 “도로 살수는 2월 1일부터 10일까지 쉬어줘”처럼 적을 수 있습니다.')


def requested(tail, prefix=''):
    query = _PARTICLE.sub('', tail).strip(' ,，')
    prior = _PREFIX_DATE.fullmatch(prefix)
    if not _HINT.search(tail) and not (_EXCLUDE.search(tail) and (prior or re.match(_DATE, query))):
        return None
    match = _COMMAND.fullmatch(query)
    from_prefix = False
    if not match and prior:
        match = _COMMAND.fullmatch(prior['dates'] + ' ' + query)
        from_prefix = True
    if not match:
        return None, GUIDE, from_prefix
    return ('resume' if match['resume'] else 'pause', (match['first'], match['last'])), None, from_prefix


def dates(value, window):
    first, last = value
    if last is None:
        span, issue = period(first, window)
    elif short := _SHORT_DAY.fullmatch(last):
        anchor, issue = period(first, window)
        if issue:
            raise ValueError(issue)
        span, issue = period(f'{anchor[0]}~{anchor[0][:8]}{int(short[1]):02}', window)
    else:
        span, issue = period(f'{first}~{last}', window)
    if issue or not span:
        raise ValueError(issue or GUIDE)
    if window and (span[0] < window[0] or span[1] > window[1]):
        raise ValueError('운영 중단 또는 해제 날짜는 현재 비교 기간 안에서 지정해 주세요.')
    return list(span)
