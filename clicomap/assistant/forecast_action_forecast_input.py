"""Ground one archived forecast per named action, with an explicit comparison."""
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_replay_actions import ACTION_PATTERN
from .forecast_vote_question import _names


OPEN = '조치별 예보 비교'
SKILL = '경보 성능 비교'
USE = '조치마다 지정한 예보 사용'
_PREFIX = re.compile(r'(?:(?:그럼|그러면|같은\s*조건에서|조치별로)\s*)?')
_SUFFIX = r'(?:\s*(?:모델|모형|예보))?(?:\s*(?:으로|로|만))?'
_END = r'(?:\s*(?:비교해\s*줘(?:요)?|적용해\s*줘(?:요)?|써\s*줘(?:요)?|바꿔\s*줘(?:요)?|할게요))?[.?!]?'
_BETWEEN = r'(?:\s*(?:하고|쓰고|그리고|이고)|\s*[,，])?'


def _alias(text):
    if re.fullmatch(r'(?:(?:최신|최근)\s*)?관측(?:값)?\s*유지', text):
        return 'persistence'
    keys, unknown = _names(text)
    return keys[0] if len(keys) == 1 and not unknown else None


def requested(text, *, active=False):
    query = text.strip()
    hits = list(ACTION_PATTERN.finditer(query))
    if not hits or not _PREFIX.fullmatch(query[:hits[0].start()]):
        return None
    models = {}
    explicit = 0
    invalid = 0
    for index, hit in enumerate(hits):
        follows = index + 1 < len(hits)
        end = hits[index+1].start() if follows else len(query)
        tail = query[hit.end():end].strip()
        explicitly_named = re.match(r'(?:은|는|에는|에)?\s*(?:사용할\s*)?예보', tail) is not None
        match = re.fullmatch(rf'(?:(?:은|는|에는|에)\s*)?(?:(?:사용할\s*)?예보(?:는|를|로)?\s*)?'
                             rf'(?P<name>.+?){_SUFFIX}{_BETWEEN if follows else _END}', tail)
        name = _alias(match['name'].strip()) if match else None
        if name:
            explicit += 1
            if hit.lastgroup in models and models[hit.lastgroup] != name:
                invalid += 1
            models[hit.lastgroup] = name
        elif explicitly_named:
            explicit += 1
            invalid += 1
        else:
            invalid += 1
    if not explicit or (not active and explicit != len(hits)):
        return None
    return {} if invalid else models


def choice_label(action, label):
    return f'{RESPONSE_ACTIONS[action]} 예보는 {label}로'


def reference(text):
    match = re.fullmatch(r'(?:공통\s+)?(.+?)(?:\s*기준)?(?:과|와)\s*(?:달라진|바뀐)\s*날(?:짜)?[.?!]?', text)
    return _alias(match[1].strip()) if match else None
