"""Recognize dated evidence questions without leaving a timing comparison."""
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from . import forecast_notice_day_question as notice_day
from .forecast_missed_day_question import DAY, _choose_day
from .forecast_policy_replay import MODEL_TEXT
from .forecast_uncertainty_intake import models


OPEN = '시점 변경안의 날짜 근거 보기'
BACK = '시점 비교 요약으로 돌아가기'
_ACTION_KEYS = {label: key for key, label in RESPONSE_ACTIONS.items()}
_ACTIONS = '|'.join(map(re.escape, _ACTION_KEYS))
_MODEL = '|'.join(f'(?:{value})' for value in MODEL_TEXT.values())
_MODEL_PREFIX = re.compile(rf'^(?P<model>{_MODEL})\s*(?:기준(?:으로)?|에서는|에서)\s*', re.I)
_SIDE = re.compile(r'^(?P<side>두\s*조치\s*함께\s*바꾼\s*안|동시\s*변경안|변경안|기존안)(?:에서는|에서|은|의)\s*')
_SIDE_ACTION = re.compile(rf'^(?P<action>{_ACTIONS})만\s*바꾼\s*안(?:에서는|에서|은|의)\s*')
_WITH_ACTION = re.compile(rf'^(?P<day>{DAY}|그\s*날|해당\s*일|이\s*날)(?P<tail>에|은|는|의)?\s*'
                          rf'(?P<action>{_ACTIONS})(?:의|이|가|은|는|을|를)?\s*(?P<rest>.+)$')


def command(day, action, name=None):
    prefix = f'{name} 기준 ' if name else ''
    return f'{prefix}{day} {RESPONSE_ACTIONS[action]} 판단 근거'


def requested(text, previous=None):
    old = previous or {}
    action, model, variant = old.get('action'), old.get('model'), old.get('variant')
    if match := _MODEL_PREFIX.match(text):
        model = models(match['model'])[0][0]
        text = text[match.end():]
    if match := _SIDE.match(text):
        variant = 'base' if match['side'] == '기존안' else 'changed'
        text = text[match.end():]
    elif match := _SIDE_ACTION.match(text):
        variant = _ACTION_KEYS[match['action']]
        text = text[match.end():]
    if match := _WITH_ACTION.match(text):
        action = _ACTION_KEYS[match['action']]
        text = f'{match["day"]}{match["tail"] or ""} {match["rest"]}'
    if text == OPEN:
        return dict(parts=[], action=action, model=model, variant=variant)
    text = re.sub(r'(?:시행|집행)(?=(?:을)?\s*(?:못|안|하지))', '대응', text)
    state = dict(notice_weight=True, notice_day=previous)
    matched = notice_day.requested(text, state)
    if not matched or 'notice_day' not in matched:
        return None
    focus = matched['notice_day']
    if focus.get('case') is not None:
        return None
    parts = focus['parts'] or old.get('parts', [])
    return dict(parts=parts, action=focus.get('action') or action, model=model, variant=variant)


def select_day(observations, focus):
    dates = sorted(observations)
    if not focus['parts']:
        return None, '현재 시점 비교에서 어느 날의 판단과 예산을 볼까요?', dates
    day, prompt, options = _choose_day(dates, focus, ())
    return day, prompt, options or dates


def variant_for(focus, joint, target):
    value = focus.get('variant')
    if joint:
        if value in target:
            return ('first', 'second')[target.index(value)]
        if value in (None, 'changed'):
            return 'joint'
        return 'base' if value == 'base' else None
    if value in (None, 'changed', target):
        return 'after'
    return 'before' if value == 'base' else None
