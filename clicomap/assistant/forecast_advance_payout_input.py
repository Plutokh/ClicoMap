"""Read a request to move one existing payment without changing its account."""
import re
from datetime import date

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT

from .forecast_replay_actions import ACTION_TEXT


CLEAR = '지급일 변경 취소'
_DATE = r'(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|(?:[0-9]{4}\s*년\s*)?[0-9]{1,2}\s*월\s*[0-9]{1,2}\s*일)'
_ACCOUNT = rf'(?:공통(?:\s*재원)?|(?:{"|".join(ACTION_TEXT.values())})\s*전용(?:\s*재원)?)'
_MOVE = re.compile(
    rf'^(?:(?:그럼|그러면|같은\s*예산에서)\s+)*(?P<source>{_DATE}|마지막)\s*'
    rf'(?:(?:의\s*)?(?P<account>{_ACCOUNT})\s*)?지급(?:일|액)?(?:을|를|에서)?\s*'
    rf'(?P<target>{_DATE})(?:으로|로)\s*앞당(?:겨(?:\s*(?:줘(?:요)?|서\s*비교해\s*줘(?:요)?))?|기면)'
    r'(?:\s*(?:비교해\s*줘(?:요)?|어떨까(?:요)?))?[.?!。！？]?$'
)
_KOREAN = re.compile(r'(?:(?P<year>[0-9]{4})\s*년\s*)?(?P<month>[0-9]{1,2})\s*월\s*(?P<day>[0-9]{1,2})\s*일')
_EXAMPLE = '예를 들어 “3월 1일 공통 지급을 2월 20일로 앞당겨줘”처럼 알려주세요.'


def account_label(key):
    return '공통 재원' if key == SHARED_ACCOUNT else f'{RESPONSE_ACTIONS[key]} 전용 재원'


OPTIONS = {f'{account_label(key)} 지급 적용': key for key in (SHARED_ACCOUNT, *RESPONSE_ACTIONS)}


def requested(text):
    if '지급' not in text or '앞당' not in text:
        return None
    match = _MOVE.fullmatch(text.strip())
    if not match:
        return None, '앞당길 한 건의 기존 지급일과 새 지급일을 확인해 주세요. ' + _EXAMPLE
    account = match['account']
    if account:
        account = SHARED_ACCOUNT if account.startswith('공통') else next(
            key for key, pattern in ACTION_TEXT.items() if re.match(pattern, account))
    return dict(source=match['source'], target=match['target'], account=account), None


def _within(text, start, end):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    try:
        if (match := _KOREAN.fullmatch(text)) is None:
            days = [date.fromisoformat(text)]
        elif match['year']:
            days = [date(int(match['year']), int(match['month']), int(match['day']))]
        else:
            days = []
            for year in range(first.year, last.year + 1):
                try:
                    days.append(date(year, int(match['month']), int(match['day'])))
                except ValueError:
                    continue
    except ValueError:
        days = []
    return [day.isoformat() for day in days if first <= day <= last]


def resolve(query, releases, start, end):
    if not releases:
        return None, ('기존 분할 지급 일정이 있어야 한 건의 지급일을 앞당길 수 있습니다.', ())
    target = _within(query['target'], start, end)
    if len(target) != 1:
        return None, ('새 지급일을 분석 기간 안의 실제 연·월·일로 알려주세요.', ())
    eligible = [row for row in releases if query['account'] is None or row['account'] == query['account']]
    if not eligible:
        return None, ('선택한 재원의 지급 일정이 없습니다. ' + _EXAMPLE, ())
    if query['source'] == '마지막':
        source = [max(row['date'] for row in eligible)]
    else:
        source = _within(query['source'], start, end)
        if len(source) != 1:
            return None, ('기존 지급일을 분석 기간 안의 실제 연·월·일로 알려주세요.', ())
    choices = [row for row in eligible if row['date'] == source[0]]
    if not choices:
        return None, (f'{source[0]}에 해당하는 지급 일정이 없습니다. ' + _EXAMPLE, ())
    if target[0] >= source[0]:
        return None, (f'{source[0]}보다 앞선 날짜를 새 지급일로 알려주세요.', ())
    if len(choices) > 1:
        options = tuple(option for option, key in OPTIONS.items() if any(row['account'] == key for row in choices))
        return None, (f'{source[0]}에 여러 지급이 있습니다. 어느 재원의 지급을 앞당길까요?', options)
    return dict(source=source[0], target=target[0], account=choices[0]['account']), None
