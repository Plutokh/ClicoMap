"""Resolve read-only comparison of two forecast alert statistics."""
import re

from clicomap.planning.forecast_decision import RESPONSE_RULES
from clicomap.planning.forecast_replay_rule_comparison import compare, matching_scenarios


COMPARE_RULES = '경보 기준별 대응일과 비용을 비교해줘'
CONFIRM_RULES = '같은 조건에서 두 경보 기준으로 계산'
BACK_RULES = '기존 대응 결과로 돌아가기'
OPTIONS = {f'{RESPONSE_RULES[a]}과 {RESPONSE_RULES[b]} 비교': (a, b)
           for a, b in (('point', 'upper'), ('point', 'lower'), ('upper', 'lower'))}
_STATS = {'point': r'점\s*예측|예상값|예측\s*(?:중심|중앙)값', 'upper': r'(?:예측(?:\s*범위)?\s*)?상한',
          'lower': r'(?:예측(?:\s*범위)?\s*)?하한'}
_TERM = '|'.join(f'(?:{pattern})' for pattern in _STATS.values())
_PAIR = rf'(?P<left>{_TERM})\s*(?:기준)?\s*(?:과|와|랑|대비|·)\s*(?P<right>{_TERM})\s*(?:기준)?'
_GENERIC = (r'(?:(?:그럼|그러면)\s*)?경보\s*기준(?:별|에\s*따른|을\s*바꾸면|을\s*달리하면)\s*'
            r'(?:시행|대응|놓친|결과|비용).{0,28}(?:비교|차이|달라).{0,7}[?!.]?')
PICK = '어떤 두 경보 기준의 대응일과 비용을 비교할까요?'
CONFIRM = '한쪽 경보 기준의 결과가 아직 없습니다. 같은 예보·운영일·지급·예산으로 두 기준을 계산할까요?'


def requested_rules(text, previous=None):
    text = text.strip()
    if text in OPTIONS:
        return dict(rule_comparison=True, rules=list(OPTIONS[text])) if (previous or {}).get('rule_comparison') else None
    if re.fullmatch(_GENERIC, text) and not re.search(r'\d|감축|건강|변경해|바꿔줘|비교하지', text):
        return dict(rule_comparison=True, rules=[])
    pair = re.match(rf'(?:(?:그럼|그러면)\s*)?{_PAIR}', text)
    if not pair:
        return None
    tail = re.sub(r'^(?:은|는|을|를)\s*', '', text[pair.end():].strip()).rstrip('?!.')
    if (len(tail) > 45 or re.search(r'\d|예산|기간|감축|건강|바꿔\s*줘|말고|제외|비교하지', tail)
            or not re.search(r'비교|차이|달라', tail) or not re.search(r'대응|비용|집행|놓친|시행', tail)):
        return None
    rules = _rules(pair)
    return dict(rule_comparison=True, rules=rules) if rules else None


_BUDGET_SCOPE = re.compile(rf'(?:(?:그럼|그러면)\s*)?{_PAIR}\s*(?:(?:에서|으로)\s*(?:모두|각각|둘\s*다)?|(?:둘\s*다|모두|각각)(?:에서|로)?)\s*[,，]?\s*')


def budget_scope(text):
    text = text.strip()
    match = _BUDGET_SCOPE.match(text)
    if match and (rules := _rules(match)):
        return rules, text[match.end():]
    return [], text


def single_budget_rule(text, *, prefix=False):
    """Read an explicit alert rule in a comparison or a short confirmation."""
    query = text.strip()
    start = r'(?:(?:그럼|그러면)\s*)?(?P<stat>' + _TERM + ')'
    if prefix:
        match = re.match(start + r'\s*(?:기준)?\s*(?:에서|으로)\s*[,，]?\s*', query)
    else:
        match = re.fullmatch(start + r'\s*(?:기준)?\s*(?:만|으로|이요)?[?!.]?', query)
    if not match:
        return None, query
    rule = next(key for key, pattern in _STATS.items() if re.fullmatch(pattern, match['stat']))
    return rule, query[match.end():]


def budget_scopes(text):
    for match in _BUDGET_SCOPE.finditer(text):
        if not _rules(match) or (match.start() and text[match.start() - 1].isalnum()):
            continue
        yield match.span()


def _rules(pair):
    rules = [next(key for key, pattern in _STATS.items() if re.fullmatch(pattern, pair[group])) for group in ('left', 'right')]
    return rules if len(set(rules)) == 2 else []


def pair_label(pair):
    row = pair[0]
    parts = [row['label'], row.get('plan', '지정 조치')]
    if 'release_profile' in row:
        parts.append('시작일 전액' if row['release_profile'] == 'upfront' else '지정 지급')
    if 'calendar_profile' in row:
        parts.append('매일 운영 가능' if row['calendar_profile'] == 'open' else '지정 운영일')
    return ' · '.join(parts)


def summarize(replay, scope):
    rules = scope['rules']
    if not rules:
        return PICK
    try:
        matched = matching_scenarios(replay, rules)
        if not matched:
            return CONFIRM
        pair = matched[0]
        dates = compare(replay, pair)
    except ValueError as exc:
        return str(exc)
    a, b = pair
    first, second = (RESPONSE_RULES[key] for key in rules)
    return (f'{pair_label(pair)}의 {first}와 {second}를 비교했습니다. '
            f'고농도일 대응은 {a["events_served"]}일과 {b["events_served"]}일, 평상시 대응은 '
            f'{a["non_events_served"]}일과 {b["non_events_served"]}일입니다. 기준을 바꿔 새로 대응한 고농도일 '
            f'{dates["gained"]}일과 빠진 {dates["lost"]}일을 결과에서 확인할 수 있습니다.')
