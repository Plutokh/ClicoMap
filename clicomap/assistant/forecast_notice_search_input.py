"""Ground explicit candidate dates and policy targets in the saved notice scope."""
from datetime import date, timedelta
from math import prod
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_notice_search import MAX_CASES, Search

from . import forecast_replay_pause as pause
from .extraction_grounding import MONEY_NUM
from .forecast_replay_actions import ACTION_PATTERN, read_cost


OPEN = '공지일 후보 비교'
MODELS = '같은 후보 예보별 비교'
BASELINE = '기준 예보 후보 비교'
BUDGET_BACK = '공지일 조합 보기'
BUDGET_GUIDE = '어느 총예산까지 늘려 볼까요? 예를 들어 “예산을 8억원까지 늘리면 목표를 맞출 수 있어?”라고 물을 수 있습니다.'
GUIDE = ('비교할 조치와 공지일의 범위 또는 날짜를 알려주세요. '
         '예를 들어 “공지일 후보 비교: 도로 살수 4월 2일부터 4일까지, 취소 비용 최소”라고 적을 수 있습니다.')
_HEAD = re.compile(r'^(?:(?:그럼|그러면|이번에는)\s+)?(?:중단\s*)?공지(?:\s*일|\s*날짜)?\s*후보'
                   r'(?:에서|는|를)?\s*(?:조합\s*)?(?:비교\s*)?[:：]?\s*')
_NOTICE_RANGE = re.compile(r'공지(?:\s*일|\s*날짜)')
_PARTS = re.compile(r'\s*[,，;；\n]+\s*|[.!?。！？]\s+|\s+그리고\s+')
_ENDING = re.compile(r'\s*(?:로|으로)?\s*(?:(?:비교|탐색)(?:해\s*줘(?:요)?|할래요)?|'
                     r'바꿔\s*줘(?:요)?|유지해\s*줘(?:요)?|찾아\s*줘(?:요)?)?\s*[.!?。！？]?$')
_SUBJECT = re.compile(rf'^(?P<action>{ACTION_PATTERN.pattern})(?:은|는|의)?\s*'
                      rf'(?:(?P<service>{pause._DATE})\s*(?:운영\s*)?중단\s*건(?:의)?\s*)?'
                      r'(?:공지(?:\s*일|\s*날짜)?\s*(?:후보|범위)?(?:은|는|을|를)?\s*)?[:：]?\s*')
_SPAN = re.compile(pause._SPAN)
_DAY = re.compile(pause._DATE)
_SPLIT_DAY = re.compile(r'\s*(?:및|또는|와|과|/)\s*')
_LIMIT = re.compile(r'(고농도(?:일)?|평상시(?:일)?)(?:에)?\s*(?:대응(?:일|을|은|은\s*)?\s*)?'
                    r'(?:(최소|최대)\s*)?(\d{1,3})\s*일\s*(이상|이하)?')
_OBJECTIVE = (
    ('fee', re.compile(r'(?:직접\s*)?취소\s*(?:비용|수수료)(?:를|이)?\s*(?:최소(?:화(?:해\s*줘)?|인)?|가장\s*적은)(?:\s*조합)?')),
    ('spend', re.compile(r'(?:순\s*집행액|총\s*지출)(?:을|이)?\s*(?:최소(?:화(?:해\s*줘)?|인)?|가장\s*적은)(?:\s*조합)?')),
    ('high', re.compile(r'고농도(?:일)?\s*대응(?:일|을|이)?\s*(?:최대(?:화(?:해\s*줘)?|인)?|가장\s*많은)(?:\s*조합)?')),
)
_MODEL_COMPARISON = re.compile(r'(?:(?:그럼|그러면)\s+)?같은\s*(?:공지(?:일|\s*날짜)\s*)?후보(?:를|는)?\s*'
                               r'(?:예보|모델)\s*별(?:로)?\s*비교(?:해\s*줘(?:요)?)?[.!?]?$')
_DIAGNOSIS = re.compile(
    r'(?:그럼|그러면)?(?:(?:왜)?(?:공통)?(?:대응)?(?:목표|조건)(?:를|을)?'
    r'(?:미충족이유|미충족원인|못맞췄어(?:요)?|못맞췄나요|못맞췄는지|충족하지못했어(?:요)?|미충족이야(?:요)?)|'
    r'(?:어느|어떤)(?:예보|모델)(?:가|이|에서)?(?:공통)?(?:목표|조건)(?:를|을)?'
    r'(?:못맞췄어(?:요)?|못맞췄나요|충족하지못했어(?:요)?|미충족이야(?:요)?)|어떤조건이얼마나부족해(?:요)?)'
)
_BUDGET_HEAD = (r'^(?:(?:그럼|그러면)\s+)?(?:(?:같은\s*)?(?:공지(?:일)?\s*)?후보에서\s*)?'
                r'(?:(?:현재|기존)\s*)?(?:총\s*)?예산(?:을|은|이|는)?\s*')
_BUDGET_INTENT = re.compile(_BUDGET_HEAD + r'.*(?:까지|늘리|증액|올리|상한|한도)')
_BUDGET_LIMIT = re.compile(
    _BUDGET_HEAD + rf'(?:최대\s*)?(?P<money>{MONEY_NUM}\s*(?:원|억))\s*(?:까지|상한으로|한도로)\s*'
    r'(?:(?:늘리면|올리면|증액하면|늘렸을\s*때|올렸을\s*때|늘려서|올려서)\s*)?'
    r'(?:(?:같은\s*)?(?:목표|조건)(?:를|을|에)?\s*)?'
    r'(?:(?:맞출|달성할|충족할)\s*수\s*(?:있어|있나요|있을까)(?:요)?|'
    r'가능(?:해(?:요)?|할까(?:요)?|한지)|비교해\s*줘(?:요)?|검토해\s*줘(?:요)?)?[.!?。！？]?$')
_BUDGET_REPLY = re.compile(rf'(?P<money>{MONEY_NUM}\s*(?:원|억))\s*(?:까지)?\s*(?:이?요)?[.!?。！？]?$')


def compares_models(text):
    return bool(_MODEL_COMPARISON.fullmatch(text))


def asks_diagnosis(text):
    return bool(_DIAGNOSIS.fullmatch(re.sub(r'\s+', '', text).rstrip('.!?。！？')))


def budget_probe(text, *, followup=False):
    if followup and (match := _BUDGET_REPLY.fullmatch(text)):
        return read_cost('예산 ' + match['money'], '예산')
    if _BUDGET_INTENT.match(text):
        match = _BUDGET_LIMIT.fullmatch(text)
        if not match:
            return None, BUDGET_GUIDE
        return read_cost('예산 ' + match['money'], '예산')
    return None


def _dates(text):
    if match := _SPAN.fullmatch(text):
        return [[match['first'], match['last']]]
    parts = _SPLIT_DAY.split(text)
    return [[part, None] for part in parts] if len(parts) > 1 and all(_DAY.fullmatch(part) for part in parts) else None


def requested(text, previous=None):
    text = text.strip()
    heading = _HEAD.match(text)
    if not heading and not (_NOTICE_RANGE.search(text) and re.search(r'비교|최소|최대', text)):
        return None
    body = text[heading.end():] if heading else text
    scopes, settings = [], {}
    for raw in _PARTS.split(body):
        clause = _ENDING.sub('', raw.strip(), count=1).strip()
        if not clause:
            continue
        if match := _SUBJECT.match(clause):
            dates = _dates(clause[match.end():].strip())
            if not dates:
                return None, GUIDE
            action = ACTION_PATTERN.fullmatch(match['action']).lastgroup
            scopes.append(dict(action=action, service=match['service'], dates=dates))
            continue
        if match := _LIMIT.fullmatch(clause):
            name, prefix, days, suffix = match.groups()
            allowed = ('최소', '이상') if name.startswith('고농도') else ('최대', '이하')
            if not (prefix or suffix) or (prefix and prefix != allowed[0]) or (suffix and suffix != allowed[1]):
                return None, '고농도는 최소 대응일, 평상시는 최대 대응일로 알려주세요.'
            key, value = ('min_high' if name.startswith('고농도') else 'max_ordinary'), int(days)
        else:
            key = 'objective'
            value = next((key for key, pattern in _OBJECTIVE if pattern.fullmatch(clause)), None)
            if value is None and clause not in ('정렬 없이', '정렬 안 함'):
                return None, GUIDE
        if key in settings and settings[key] != value:
            return None, '같은 조건에 서로 다른 목표가 있습니다. 사용할 목표를 하나만 알려주세요.'
        settings[key] = value
    if not scopes and not previous:
        return None, GUIDE
    if not scopes and not settings:
        return None, GUIDE
    result = {**(previous or {}), **settings}
    if scopes:
        identities = [(row['action'], row['service']) for row in scopes]
        if len(set(identities)) != len(identities):
            return None, '각 중단 건에 비교할 공지일 후보를 한 번씩 지정해 주세요.'
        result['scopes'] = scopes
    return result, None


def resolve(query, notices, window, *, target=None, max_ordinary=None):
    choices = [(item.announced,) for item in notices]
    selected = set()
    for scope in query['scopes']:
        action = scope['action']
        start = pause.dates((scope['service'], None), window)[0] if scope['service'] else None
        matches = [i for i, item in enumerate(notices) if item.action == action and (start is None or item.start == start)]
        label = RESPONSE_ACTIONS[action]
        if len(matches) != 1:
            raise ValueError(f'{label}의 비교할 중단 건을 확인해 주세요. 같은 조치의 공지가 여러 건이면 중단 시작일을 붙여 주세요.')
        index, = matches
        if index in selected:
            raise ValueError(f'{label}의 같은 중단 건에 공지일 후보를 한 번만 지정해 주세요.')
        selected.add(index)
        days = set()
        for span in scope['dates']:
            first, last = pause.dates(span, window)
            if last > notices[index].start:
                raise ValueError(f'{label}의 공지일 후보는 중단 시작일 {notices[index].start}까지 지정해 주세요.')
            beginning, ending = date.fromisoformat(first), date.fromisoformat(last)
            if (ending - beginning).days >= MAX_CASES:
                raise ValueError(f'공지 날짜 조합을 {MAX_CASES}개 이하로 좁혀 주세요.')
            days.update((beginning + timedelta(days=offset)).isoformat() for offset in range((ending - beginning).days + 1))
        choices[index] = tuple(sorted(days))
    if prod(map(len, choices)) > MAX_CASES:
        raise ValueError(f'공지 날짜 조합을 {MAX_CASES}개 이하로 좁혀 주세요.')
    return Search(tuple(choices), query.get('objective'), query.get('min_high', target), query.get('max_ordinary', max_ordinary))
