"""Clarify what an earlier decision means before replaying a saved notice candidate."""
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_action_rule_replay import short_model
from clicomap.reporting.forecast_notice_clock import build

from . import forecast_notice_clock_day_question as clock_day
from .forecast_operation_question import _ONLY_PAIR, _UNKNOWN, episode_request
from .forecast_uncertainty_intake import models as find_models


OPEN = '하루 일찍 판단하면'
JOINT = '두 조치의 판단 시점을 함께 비교'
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

_PAIR = rf'(?P<first>{_ACTION})\s*(?:과|와|,|랑|및)\s*(?P<second>{_ACTION})'
_PAIR_ONLY = re.compile(rf'{_PAIR}(?:으로|로|이요|요)?{_END}')
_JOINT_REQUEST = re.compile(rf'{_PAIR}(?:의)?\s*(?P<kind>판단|예보\s*(?:관측)?|예약\s*확정)\s*시점(?:을|은|의)?\s*'
                            r'(?:각각(?:\s*따로)?\s*바꿀\s*때와\s*(?:함께|같이)\s*바꿀\s*때|'
                            rf'각각(?:과|\s*그리고)\s*(?:함께|같이)|(?:함께|같이|동시에))\s*(?:같은\s*예산에서\s*)?'
                            rf'비교(?:해\s*줘(?:요)?)?{_END}')


def pair_command(pair):
    return '시점 비교 조치: ' + ', '.join(RESPONSE_ACTIONS[action] for action in pair)


def _pair(match):
    return [_ACTIONS[match[name]] for name in ('first','second')]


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
    overview = {key: value for key, value in old.items() if key != 'day_focus'}
    single = {key: value for key, value in overview.items() if key not in ('joint','actions')}
    if active and text == clock_day.BACK and old.get('day_focus'):
        settings = overview
    elif text == JOINT:
        settings = dict(overview, joint=True, actions=[], action=None)
    elif match := _JOINT_REQUEST.fullmatch(text):
        kind = match['kind']
        mode = 'observation' if kind.startswith('예보') else 'commitment' if kind.startswith('예약') else old['mode']
        settings = dict(overview, joint=True, actions=_pair(match), action=None, mode=mode)
    elif active and old.get('joint') and (match := _PAIR_ONLY.fullmatch(text.removeprefix('시점 비교 조치: '))):
        settings = dict(old, actions=_pair(match))
    elif match := _AMBIGUOUS.fullmatch(text):
        selected = _ACTIONS.get(match['action'])
        settings = dict(single if selected else overview, mode=None, action=selected or old.get('action'))
    elif match := _DIRECT.fullmatch(text):
        settings = dict(single, mode=MODES[match['request']], action=_ACTIONS[match['action']])
    elif match := _OBSERVE.fullmatch(text):
        settings = dict(single, mode='observation', action=_ACTIONS[match['action']])
    elif active and text in MODES:
        settings = dict(old, mode=MODES[text])
    elif active and (match := _PICK.fullmatch(text)):
        selected = _ACTIONS[match['action']]
        actions = old.get('actions', ())
        if old.get('joint'):
            settings = dict(old, actions=[actions[0],selected] if len(actions)==1 and actions[0]!=selected else [selected])
        else:
            settings = dict(old, action=selected)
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
        if old.get('day_focus'):
            settings['day_focus'] = dict(old['day_focus'], model=None)
    elif active and episode_request(text):
        settings = dict(overview, episode_view=True)
        named, _ = find_models(text)
        if _UNKNOWN.search(text):
            settings['models'] = []
        elif set(named) - set(old['models']):
            settings['models'] = named
    elif active and (focus := clock_day.requested(text, old.get('day_focus'))):
        settings = dict(old, day_focus=focus)
        settings.pop('episode_view', None)
    else:
        return None
    scope = dict(active or origin['notice_scope'])
    scope.pop('notice_operation', None)
    return dict(clock_scope=dict(scope, notice_clock=settings), clock_origin=origin)


def resolve(doc, current, report, settings):
    mode = settings['mode']
    joint = settings.get('joint')
    if mode is None:
        prompt = ('두 조치에서 어떤 시점을 바꿀까요? 관측 시점과 예약 확정일을 따로 비교할 수 있습니다.' if joint else
                  '하루 일찍 무엇을 정할까요? 예보에 반영할 관측 시점과 예약을 확정하는 날짜를 따로 비교할 수 있습니다.')
        return dict(prompt=prompt, commands=tuple(MODES))
    actions = tuple(current['notice_day_context']['action_clocks'])
    action = settings['action']
    if joint:
        pair = tuple(settings.get('actions') or (actions if len(actions)==2 else ()))
        if len(pair) != 2 or len(set(pair)) != 2 or not set(pair) <= set(actions):
            return dict(prompt='각각 바꾼 경우와 함께 바꾼 경우를 볼 조치 두 개를 골라 주세요.',
                        pair_options=actions, selected=tuple(key for key in dict.fromkeys(pair) if key in actions)[:2])
    elif action not in actions:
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
    target = pair if joint else action
    day = None
    if focus := settings.get('day_focus'):
        if not (observations := report.get('observations')):
            return dict(prompt='현재 시점 비교에는 날짜별 관측과 판단 기록이 없습니다.', case_info=candidate)
        day, prompt, options = clock_day.select_day(observations, focus)
        if prompt:
            return dict(prompt=prompt, choices=options, case_info=candidate)
        side = clock_day.variant_for(focus, joint, target)
        if side is None:
            return dict(prompt='현재 시점 비교에서 계산한 변경안의 날짜를 알려주세요.', case_info=candidate)
        if focus['action'] and focus['action'] not in actions:
            return dict(prompt='현재 시행안에 포함된 조치의 날짜를 알려주세요.', case_info=candidate)
        if focus['model'] and focus['model'] not in selected:
            return dict(prompt='현재 시점 비교에 있는 예보로 날짜를 확인해 주세요.', options=selected, case_info=candidate)
        focus = dict(focus, side=side)
    key = (number, tuple(selected), target, mode, day)
    cached = current.get('_notice_clock')
    if (cached is None or cached[0] != key or not ({'episodes', 'prompt'} & cached[1].keys())
            or 'prompt' not in cached[1] and 'calculation_runs' not in cached[1]):
        if joint:
            from clicomap.reporting.forecast_notice_joint_clock import build as build_joint

            result = build_joint(doc, current, report, candidate, selected, target, mode, evidence_day=day)
        else:
            result = build(doc, current, report, candidate, selected, target, mode, evidence_day=day)
        cached = key, result
        current['_notice_clock'] = cached
    result = cached[1]
    if result.get('both'):
        result = dict(result, commands=tuple(label for label, value in MODES.items() if value == 'both'))
    return dict(result, case_info=candidate, day_focus=focus, episode_view=bool(settings.get('episode_view')))


def model_command(model):
    return f'시점 비교 예보: {short_model(model)}'
