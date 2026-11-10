"""Clarify what an earlier decision means before replaying a saved notice candidate."""
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_action_rule_replay import short_model
from clicomap.reporting.forecast_notice_clock import build

from .forecast_operation_question import _ONLY_PAIR
from .forecast_uncertainty_intake import models as find_models


OPEN = '하루 일찍 판단하면'
BACK = '예보·대응 비교로 돌아가기'
MODES = {'예보 관측 시점만 비교': 'observation', '예약 확정일을 하루 앞당겨 비교': 'commitment',
         '예보와 예약 확정일을 함께 앞당겨 비교': 'both'}
_ACTIONS = {label: key for key, label in RESPONSE_ACTIONS.items()}
_ACTION = '|'.join(map(re.escape, _ACTIONS))
_END = r'[?!.。？！]?'
_CASE = re.compile(rf'(?:공지일\s*)?후보\s*([1-9]\d?)\s*번(?:으로|이요|요)?{_END}')
_DIRECT = re.compile(rf'(?P<action>{_ACTION})(?:의|은|는|를|을)?\s*(?P<request>{"|".join(map(re.escape, MODES))}){_END}')
_OBSERVE = re.compile(rf'(?P<action>{_ACTION})(?:의|은|는)?\s*전날(?:과|이랑|,)?\s*이틀\s*전\s*'
                      rf'(?:관측\s*)?예보(?:로|의)?\s*(?:대응(?:을)?\s*)?비교(?:해\s*줘(?:요)?)?{_END}')
_AMBIGUOUS = re.compile(rf'(?:그럼\s*)?(?:(?P<action>{_ACTION})(?:의|은|는|를|을)?\s*)?'
                        r'(?:하루\s*(?:더\s*)?(?:일찍|먼저)\s*(?:판단|결정)(?:하면|한다면)|판단을\s*하루\s*앞당기면)'
                        rf'(?:\s*(?:같은\s*예산에서\s*)?(?:(?:시행|대응|비용)(?:이|은|는)?\s*)?'
                        rf'(?:어떻게\s*달라(?:져(?:요)?|지나요)|비교(?:해\s*줘(?:요)?)?))?{_END}')
_PICK = re.compile(rf'(?P<action>{_ACTION})(?:으로|로|이요|요|만)?{_END}')


def requested(text, previous):
    state = previous or {}
    active = state.get('clock_scope')
    origin = state['clock_origin'] if active else state
    if 'notice_scope' not in origin:
        return None
    if active and text == BACK:
        return dict(back=True)
    operation = origin['forecast_operation_pair']
    old = active['notice_clock'] if active else dict(case=operation.get('case'), models=operation['models'],
                                                    action=None, mode=None)
    if match := _AMBIGUOUS.fullmatch(text):
        settings = dict(old, mode=None, action=_ACTIONS.get(match['action']) or old.get('action'))
    elif match := _DIRECT.fullmatch(text):
        settings = dict(old, mode=MODES[match['request']], action=_ACTIONS[match['action']])
    elif match := _OBSERVE.fullmatch(text):
        settings = dict(old, mode='observation', action=_ACTIONS[match['action']])
    elif active and text in MODES:
        settings = dict(old, mode=MODES[text])
    elif active and (match := _PICK.fullmatch(text)):
        settings = dict(old, action=_ACTIONS[match['action']])
    elif active and (match := _CASE.fullmatch(text)):
        settings = dict(old, case=int(match[1]))
    elif active and text.startswith('시점 비교 예보: '):
        model_text = text.removeprefix('시점 비교 예보: ')
        if not _ONLY_PAIR.fullmatch(model_text):
            return None
        chosen, _ = find_models(model_text)
        if not chosen:
            return None
        settings = dict(old, models=chosen)
    else:
        return None
    scope = dict(active or origin['notice_scope'])
    scope.pop('notice_operation', None)
    return dict(clock_scope=dict(scope, notice_clock=settings), clock_origin=origin)


def resolve(doc, current, report, settings):
    mode = settings['mode']
    if mode is None:
        return dict(prompt='하루 일찍 무엇을 정할까요? 예보에 반영할 관측 시점과 예약을 확정하는 날짜를 따로 비교할 수 있습니다.',
                    commands=tuple(MODES))
    actions = tuple(current['notice_day_context']['action_clocks'])
    action = settings['action']
    if action not in actions:
        return dict(prompt='어느 조치의 시점을 비교할까요?', commands=tuple(RESPONSE_ACTIONS[key] for key in actions))
    candidates = report['cases']
    number = settings['case']
    candidate = next((case for case in candidates if case['index'] == number), None) if number else None
    if candidate is None:
        if number is None and len(candidates) == 1:
            candidate = candidates[0]
        else:
            return dict(prompt='같은 예산에서 어느 공지일 후보를 볼까요?', candidates=candidates)
    selected = settings['models']
    options = tuple(row['model'] for row in candidate['forecasts'] if row['model'])
    if not selected or not set(selected) <= set(options):
        return dict(prompt='관측 시점을 비교할 예보를 골라 주세요.', options=options, case=candidate)
    key = (number, tuple(selected), action, mode)
    cached = current.get('_notice_clock')
    if cached is None or cached[0] != key:
        result = build(doc, current, report, candidate, selected, action, mode)
        cached = key, result
        current['_notice_clock'] = cached
    result = cached[1]
    if result.get('both'):
        result = dict(result, commands=tuple(label for label, value in MODES.items() if value == 'both'))
    return dict(result, case_info=candidate)


def model_command(model):
    return f'시점 비교 예보: {short_model(model)}'
