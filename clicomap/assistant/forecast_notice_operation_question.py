"""Clarify the notice candidate, forecast pair and exact budget before comparing."""
import re

from clicomap.reporting.forecast_notice_comparison_answer import answer
from clicomap.reporting.forecast_notice_operation import build

from . import forecast_notice_response_weight_input as weights


_CASE = re.compile(r'(?:공지일\s*)?후보\s*([1-9]\d?)\s*번(?:에서|의|은|는|으로)?\s*(.*)')
_REPLY = re.compile(r'(?:이요|요)?[?!.]?')
EXPAND = '같은 후보 예보별 비교'


_CLOCK_TEXT = r'이틀\s*전|2\s*일\s*전|전날|하루\s*전|1\s*일\s*전'
_HORIZON = re.compile(_CLOCK_TEXT)
_HIGH = re.compile(r'고농도일(?:\s*(?:만|의|기준|예보|오차|비교|에서|구간|포함률|과소|평균))')
_ALL = re.compile(r'전체(?:\s*관측일)?|모든\s*관측일')
_METRIC = {
    'coverage': r'포함률|(?:예측|예보)\s*(?:범위|구간)(?:가|이|에)?\s*(?:잘|더\s*잘)\s*(?:맞|들)',
    'interval': r'구간\s*점수', 'underprediction': r'과소\s*예측', 'mae': r'평균\s*(?:절대\s*)?오차|MAE',
}
_LENS_REPLY = re.compile(
    rf'(?:(?:그럼|그러면)\s*)?(?:(?:{_CLOCK_TEXT})\s*(?:(?:과|와|이랑|,|및)\s*(?:{_CLOCK_TEXT})\s*)?(?:예보)?\s*)?'
    r'(?:(?:전체\s*(?:관측일)?|고농도일)\s*(?:의\s*)?)?(?:예보\s*)?(?:범위\s*)?'
    r'(?:(?:' + '|'.join(_METRIC.values()) + r')\s*)?(?:둘\s*다\s*)?(?:만|로|으로|은|는|도|기준으로)?\s*'
    r'(?:보면|보여\s*줘(?:요)?|알려\s*줘(?:요)?|비교(?:해\s*줘(?:요)?)?)?[?!.]?', re.I)


def requested(text, previous, active=None):
    from .forecast_operation_question import OPEN, episode_request, requested as operation

    old = (previous or {}).get('forecast_operation_pair')
    opened = bool((previous or {}).get('notice_scope'))
    notice = opened or weights.supports((active or {}).get('previous_choice') if (active or {}).get('notice_weight') else active)
    case = None
    if match := _CASE.fullmatch(text):
        case, text = int(match[1]), match[2]
        if opened and _REPLY.fullmatch(text):
            return dict(old, case=case)
    if not notice and case is None:
        return None
    horizons = {2 if re.match(r'이틀|2', part) else 1 for part in _HORIZON.findall(text)}
    subset = True if _HIGH.search(text) else False if _ALL.search(text) else None
    metric = next((key for key, pattern in _METRIC.items() if re.search(pattern, text, re.I)), None)
    scope = operation(text, previous)
    if scope is None and notice and metric and re.search(r'대응|시행|집행|순집행액', text):
        scope = operation(f'{OPEN} {text}', previous)
    if scope is None and opened and (horizons or subset is not None or metric) and _LENS_REPLY.fullmatch(text):
        scope = dict(old)
    if scope is None or scope.get('from_base') or scope.get('back'):
        return None
    if case is not None:
        scope['case'] = case
    if notice:
        for key in ('skill_horizon', 'skill_high', 'skill_metric'):
            if key in (old or {}):
                scope.setdefault(key, old[key])
        if horizons:
            scope['skill_horizon'] = next(iter(horizons)) if len(horizons) == 1 else None
        if subset is not None:
            scope['skill_high'] = subset
        if metric:
            scope['skill_metric'] = metric
        if not episode_request(text) and (horizons or subset is not None or metric):
            scope['view'] = 'skill'
    return scope


def prepare(doc, settings, previous, original, resolver, budget_reply=None):
    active = (original or {}).get('notice_scope') or previous or {}
    parent = active['previous_choice'] if active.get('notice_weight') else active
    if not weights.supports(parent):
        return None
    case = settings.get('case') or (original or {}).get('forecast_operation_pair', {}).get('case')
    if case is None:
        case = (active.get('notice_day') or active.get('frontier') or {}).get('case')
    settings['case'] = case
    scope = dict(ratio=None, issue=None, notice_operation=settings)
    if budget_reply is not None:
        scope.update(notice_amount=budget_reply['notice_amount'], budget_issue=budget_reply['budget_issue'])
    return weights.prepare(doc, scope, parent, active, resolver)


def resolve(doc, current, report, settings):
    cases = report['cases']
    number = settings.get('case')
    if number is None and len(cases) != 1:
        return dict(prompt='어느 공지일 후보에서 두 예보의 대응을 비교할까요?', candidates=cases)
    case = next((row for row in cases if row['index'] == number), None) if number is not None else cases[0]
    if case is None:
        return dict(prompt='현재 비교에 있는 공지일 후보 번호를 골라 주세요.', candidates=cases)
    options = tuple(row['model'] for row in case['forecasts'] if row['model'])
    pair = settings['models']
    if len(options) < 2:
        return dict(prompt='이 후보에 대해 같은 공지일을 여러 예보로 계산해 주세요.', expand=True, case=case)
    if settings['issue'] or len(pair) != 2 or not set(pair) <= set(options):
        return dict(prompt=settings['issue'] or '이 공지일 후보에 계산된 예보 두 가지를 골라 주세요.',
                    options=options, proposed=pair, case=case)
    key = case['index'], tuple(pair)
    cached = current.get('_notice_operation')
    if cached is None or cached[0] != key or 'episodes' not in cached[1]:
        cached = key, build(doc, current, report, case, pair)
        current['_notice_operation'] = cached
    return dict(result=cached[1], case=case, candidates=cases)


def summarize(value, scope):
    return value['prompt'] if 'prompt' in value else answer(value['result'], scope)
