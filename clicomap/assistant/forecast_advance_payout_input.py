"""Ground payment-date changes in the original installments of each account."""
import re
from datetime import date

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT

from .forecast_replay_actions import ACTION_TEXT


CLEAR = '지급일 변경 취소'
_DATE = r'(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|(?:[0-9]{4}\s*년\s*)?[0-9]{1,2}\s*월\s*[0-9]{1,2}\s*일)'
_ACCOUNT = rf'(?:공통(?:\s*재원)?|(?:{"|".join(ACTION_TEXT.values())})\s*전용(?:\s*재원)?)'
_PREFIX = r'(?:(?:그럼|그러면|이번에는|같은\s*예산에서)\s+)*'
_VERBS = {'앞당': 'earlier', '미루': 'later', '미뤄': 'later', '늦추': 'later', '늦춰': 'later',
          '옮기': 'either', '옮겨': 'either', '바꾸': 'either', '바꿔': 'either', '변경': 'either'}
_HINT = re.compile('|'.join(_VERBS))
_REQUEST_HEAD = re.compile(rf'^{_PREFIX}(?:(?:{_DATE}|마지막)\s*(?:의\s*)?)?(?:{_ACCOUNT}\s*)?지급')
_MOVE = re.compile(
    rf'^{_PREFIX}(?P<source>{_DATE}|마지막)\s*'
    rf'(?:(?:의\s*)?(?P<account>{_ACCOUNT})\s*)?지급(?:일|액)?(?:을|를|에서)?\s*'
    rf'(?P<target>{_DATE})(?:으로|로)'
    r'(?:\s*(?P<verb>앞당(?:겨|기(?:면|고))|미루(?:면|고)|미뤄|늦추(?:면|고)|늦춰|옮기(?:면|고)|옮겨|바꾸(?:면|고)|바꿔|변경(?:해|하고)?)'
    r'(?:\s*(?:줘(?:요)?|서\s*비교해\s*줘(?:요)?|비교해\s*줘(?:요)?|어떨까(?:요)?))?)?[.?!。！？]?$'
)
_SEPARATOR = re.compile(r'\s*(?:[,;，；]\s*(?:(?:그리고|또)\s+)?|\n+|\s+(?:그리고|또)\s+|(?<=고)\s+(?=[0-9]|마지막))\s*')
_INDEXED = re.compile(r'지급 변경 ([1-9][0-9]?)번 · (.+)')
_KOREAN = re.compile(r'(?:(?P<year>[0-9]{4})\s*년\s*)?(?P<month>[0-9]{1,2})\s*월\s*(?P<day>[0-9]{1,2})\s*일')
_EXAMPLE = '예를 들어 “3월 1일 공통 지급을 2월 20일로 앞당겨줘”처럼 알려주세요.'


def account_label(key):
    return '공통 재원' if key == SHARED_ACCOUNT else f'{RESPONSE_ACTIONS[key]} 전용 재원'


OPTIONS = {f'{account_label(key)} 지급 적용': key for key in (SHARED_ACCOUNT, *RESPONSE_ACTIONS)}


def requested(text):
    text = text.strip()
    if (not _REQUEST_HEAD.match(text) or not _HINT.search(text) or _INDEXED.fullmatch(text)
            or re.search(r'환급(?:금|액)?\s*지급', text)):
        return None
    parts = [_MOVE.fullmatch(part) for part in _SEPARATOR.split(text)]
    if len(parts) > 48 or not all(parts) or not parts[-1]['verb']:
        return None, '바꿀 지급 건마다 기존 지급일과 새 지급일을 확인해 주세요. ' + _EXAMPLE
    queries = []
    for match in parts:
        account = match['account']
        if account:
            account = SHARED_ACCOUNT if account.startswith('공통') else next(
                key for key, pattern in ACTION_TEXT.items() if re.match(pattern, account))
        verb = match['verb'] or parts[-1]['verb']
        direction = next(direction for stem, direction in _VERBS.items() if verb.startswith(stem))
        queries.append(dict(source=match['source'], target=match['target'], account=account, direction=direction))
    return queries, None


def select(text, queries):
    match = _INDEXED.fullmatch(text)
    index, label = (int(match[1]) - 1, match[2]) if match else (0, text)
    if label not in OPTIONS or not (match or len(queries) == 1) or index >= len(queries):
        return None
    if queries[index]['account'] is not None:
        return None
    selected = list(queries)
    selected[index] = dict(queries[index], account=OPTIONS[label])
    return selected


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


def _resolve_one(query, releases, start, end):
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
    direction = query.get('direction', 'earlier')
    if direction == 'earlier' and target[0] >= source[0]:
        return None, (f'{source[0]}보다 앞선 날짜를 새 지급일로 알려주세요.', ())
    if direction == 'later' and target[0] <= source[0]:
        return None, (f'{source[0]}보다 늦은 날짜를 새 지급일로 알려주세요.', ())
    if target[0] == source[0]:
        return None, ('기존 날짜와 다른 새 지급일을 알려주세요.', ())
    if len(choices) > 1:
        options = tuple(option for option, key in OPTIONS.items() if any(row['account'] == key for row in choices))
        return None, (f'{source[0]}에 여러 지급이 있습니다. 어느 재원의 지급일을 바꿀까요?', options)
    return dict(source=source[0], target=target[0], account=choices[0]['account']), None


def resolve(queries, releases, start, end):
    if not releases:
        return None, ('비교할 지급일을 바꾸려면 기존 분할 지급 일정이 필요합니다.', ())
    seen, moves = set(), []
    for index, query in enumerate(queries, 1):
        move, issue = _resolve_one(query, releases, start, end)
        if issue:
            prompt, options = issue
            if len(queries) > 1:
                prefix = f'지급 변경 {index}번 · '
                prompt, options = prefix + prompt, tuple(prefix + label for label in options)
            return None, (prompt, options)
        key = move['source'], move['account']
        if key in seen:
            return None, (f'{move["source"]} {account_label(move["account"])} 지급을 두 번 지정했습니다. 새 지급일을 하나로 정해 주세요.', ())
        seen.add(key)
        moves.append(move)
    return moves, None
