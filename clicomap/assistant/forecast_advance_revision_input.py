"""Identify explicitly dated changes to reservation and refund terms."""
from datetime import date, timedelta
import re

from clicomap.planning.forecast_advance_commitment import Revision
from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_replay_actions import ACTION_PATTERN


LABELS = {'decision': '확정일', 'service': '시행일'}
BASIS_OPTIONS = {f'{label} 기준 적용': key for key, label in LABELS.items()}
_BASIS = r'(?:확정일|시행일)\s*기준(?:으로)?'
_WHEN = re.compile(
    rf'(?:(?P<before>{_BASIS})\s*[:：]?\s*)?'
    r'(?:(?P<year>20\d{2})\s*(?:년\s*|[-./]))?(?P<month>\d{1,2})\s*(?:월\s*|[-./])'
    r'(?:(?P<day>\d{1,2})\s*일?\s*)?(?:부터|이후)\s*'
    rf'(?:(?P<after>{_BASIS}|새로\s*확정하는|시행하는)\s*)?'
)
_PREFIX = re.compile(r'^(?:그럼\s+|그러면\s+|조건\s*변경\s*[:：]\s*)')
_PARTICLE = re.compile(r'^\s*(?:은|는|의|에|에는)?\s*')


def _basis(value):
    if value is None:
        return None
    return 'decision' if '확정' in value else 'service'


def header(text):
    """Return a grounded action/date and the text of its monetary fields."""
    text = _PREFIX.sub('', text.strip())
    action = ACTION_PATTERN.match(text)
    if action:
        when = _WHEN.match(_PARTICLE.sub('', text[action.end():]))
        tail = when.string[when.end():] if when else ''
    else:
        when = _WHEN.match(text)
        action = ACTION_PATTERN.match(text[when.end():]) if when else None
        tail = _PARTICLE.sub('', action.string[action.end():]) if action else ''
    if not when or not action or not re.search(r'예약금|환급', tail):
        return None
    scope = dict(action=action.lastgroup)
    try:
        value = date(int(when['year'] or 2000), int(when['month']), int(when['day'] or 1)).isoformat()
    except ValueError:
        return scope, tail
    options = {_basis(when[field]) for field in ('before', 'after') if when[field]}
    scope['effective'] = value if when['year'] else value[5:]
    if len(options) == 1:
        scope['basis'] = options.pop()
    return scope, tail


def basis_prompt(scope):
    item = next((row for row in scope.get('changes', ()) if 'basis' not in row), None)
    if item is None:
        return None, ()
    name = RESPONSE_ACTIONS[item['action']]
    return (f'{name}의 {item["effective"]} 변경은 어느 날짜를 기준으로 할까요? '
            '확정일 기준이면 그 전에 확정한 건의 금액은 그대로입니다. '
            '시행일 기준이면 그 날짜 이후 시행분의 새 조건이 예약할 때 이미 정해졌다고 가정합니다.'), tuple(BASIS_OPTIONS)


def normalized(changes, terms, start, end):
    output = []
    for item in changes:
        value = dict(item)
        effective = value['effective']
        if len(effective) == 5:
            first, last = date.fromisoformat(start), date.fromisoformat(end)
            if value['basis'] == 'decision':
                lead = timedelta(days=terms[value['action']].lead_days)
                first, last = first-lead, last-lead
            candidates = []
            for year in range(first.year, last.year + 1):
                try:
                    day = date.fromisoformat(f'{year}-{effective}')
                except ValueError:
                    continue
                if first <= day <= last:
                    candidates.append(day.isoformat())
            if len(candidates) != 1:
                name = RESPONSE_ACTIONS[value['action']]
                raise ValueError(f'{name}의 변경일은 연도를 포함해 {first.isoformat()}부터 {last.isoformat()} 사이로 알려주세요.')
            value['effective'], = candidates
        output.append(Revision(**value))
    return output
