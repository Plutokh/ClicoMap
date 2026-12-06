"""Parse the observation cutoff separately from advance commitment."""
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_replay_actions import ACTION_PATTERN


OPEN = '조치별 관측 시점 비교'
USE_SERVICE_DATE = '시행일 잔액으로 관측 시점만 비교'
COMMITMENT = '사전 확정 조건 안내'
ACCURACY = '조치별 오차·구간 비교'
SCOPE = '지급일은 그대로 두고, 시행일 잔액으로 집행합니다.'
REQUEST_SCOPE = ('조치별 마지막 관측일을 비교할 수 있습니다. 지급일은 그대로 두고 시행일의 잔액으로 집행합니다. '
                 '이 조건으로 비교할까요?')
COMMITMENT_NOTE = ('사전 확정을 계산하려면 조치별 확정일, 그날 선점할 예산, 취소 또는 변경 시 '
                   '돌려받는 금액이 필요합니다. 현재 보관 예보로는 관측 시점과 시행일 잔액을 비교할 수 있습니다.')
REFERENCES = {'공통 전날 관측과 달라진 날': 'clock_1', '공통 이틀 전 관측과 달라진 날': 'clock_2'}

_PREFIX = r'(?:(?:그럼|그러면|조치별로|같은\s*조건에서)\s*)?'
_DAY = r'(?P<day>전날|전일|이틀\s*전|하루\s*전|\d+\s*일\s*전|사흘\s*전|나흘\s*전)'
_HEAD = rf'\s*(?:(?:은|는|에는|에|을|를)\s*)?{_DAY}'
_OBS = r'\s*(?:의\s*)?(?:관측(?:\s*자료)?|자료|관측값)(?:을|를)?\s*(?:까지|기준(?:으로)?|만)?'
_COMMIT = r'(?:에\s*)?(?:예고|확정|예약|선집행)(?:하고|하되|하는\s*조건|할\s*때|하는|해\s*줘(?:요)?)?'
_TAIL = (r'\s*(?:써서|사용해서|쓰고|사용하고|으로|로|그리고|하고|각각)?'
         r'\s*(?:비교해\s*줘(?:요)?|비교|써\s*줘(?:요)?|사용해\s*줘(?:요)?|바꿔\s*줘(?:요)?)?\s*[,，.?!]?\s*')


def _horizon(text):
    word = re.sub(r'\s', '', text)
    if word[0].isdigit():
        return int(word[:-2])
    return {'전날': 1, '전일': 1, '하루전': 1, '이틀전': 2, '사흘전': 3, '나흘전': 4}[word]


def requested(text):
    query = text.strip()
    hits = list(ACTION_PATTERN.finditer(query))
    if not hits or not re.fullmatch(_PREFIX, query[:hits[0].start()]):
        return None
    clocks, needs_confirmation, seen = {}, False, False
    invalid = False
    for index, item in enumerate(hits):
        tail = query[item.end():hits[index + 1].start() if index + 1 < len(hits) else len(query)]
        if not re.match(rf'{_HEAD}(?:{_OBS}|\s*{_COMMIT})', tail):
            invalid = True
            continue
        seen = True
        if match := re.fullmatch(rf'{_HEAD}(?P<obs>{_OBS}|\s*{_COMMIT}){_TAIL}', tail):
            key, horizon = item.lastgroup, _horizon(match['day'])
            needs_confirmation |= re.fullmatch(_OBS, match['obs']) is None
            if horizon in (1, 2) and clocks.get(key, horizon) == horizon:
                clocks[key] = horizon
                continue
        invalid = True
    if not seen:
        return None
    return ({} if invalid else clocks), needs_confirmation


def choice(action, horizon):
    label = '전날' if horizon == 1 else '이틀 전'
    return f'{RESPONSE_ACTIONS[action]}은 {label} 관측까지'
