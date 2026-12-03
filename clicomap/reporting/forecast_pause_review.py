"""Compare a saved pause edit on matched action and forecast dates."""
from collections import defaultdict
from dataclasses import replace
from datetime import date

from clicomap.planning.forecast_operating_days import is_open, validate_operating_days


SCOPE = ('region', 'start', 'end')
OUTCOME = ('status', 'spent_krw', 'hold_krw', 'refund_krw', 'refund_credit_day')


def calendars(doc):
    return doc.get('policy_replay', {}).get('request', {}).get('availability', {})


def _closures(doc):
    return {key: value['closed_windows'] for key, value in calendars(doc).items() if value.get('closed_windows')}


def _actions(doc):
    return sorted(row['action'] for row in doc['policy_replay']['request'].get('actions', ()))


def reference(prior, current):
    if ('policy_replay' not in prior or any(prior.get(key) != current[key] for key in SCOPE)
            or prior.get('lineage') != current.get('lineage') or _actions(prior) != _actions(current)):
        return None
    before, after = _closures(prior), _closures(current)
    return dict(scope={key: current[key] for key in SCOPE}, actions=_actions(current), before=before, after=after) if before != after else None


def matches(doc, saved):
    return (isinstance(saved, dict) and saved.get('scope') == {key: doc[key] for key in SCOPE}
            and isinstance(saved.get('before'), dict) and saved.get('actions') == _actions(doc)
            and saved.get('after') == _closures(doc))


def earlier_services(doc, services, costs, saved):
    if not matches(doc, saved) or set(saved['before']) - set(costs):
        raise ValueError('현재 지역·기간·조치에서 다시 비교할 운영 중단 변경을 먼저 지정해 주세요.')
    original = {}
    for key in costs:
        condition = {field: value for field, value in calendars(doc).get(key, {}).items() if field != 'closed_windows'}
        if key in saved['before']:
            condition['closed_windows'] = saved['before'][key]
        if condition:
            original[key] = condition
    if original:
        original = validate_operating_days(original, costs, start=doc['start'], end=doc['end'])
    return [replace(item, operating=is_open(original.get(item.action, {}), date.fromisoformat(item.day))) for item in services]


def _metrics(record):
    values = {key: record[key] for key in ('high', 'ordinary', 'spent_krw')}
    if 'intervals' in record:
        values['minimum'] = record['intervals'][0][0] if record['intervals'] else None
    return values


def _summaries(rows):
    values = defaultdict(lambda: dict(high=0, ordinary=0, spent_krw=0))
    for row in rows:
        item = values[row['action']]
        if row['status'] == 'responded':
            item['high' if row['observed_high'] else 'ordinary'] += 1
        item['spent_krw'] += row['spent_krw']
    return values


def _paused(conditions, row):
    return any(start <= row['day'] <= end for start, end in conditions.get(row['action'], ()))


def summarize(before, after, saved):
    identity = ('day', 'action', 'as_of', 'observed_high')
    changed = []
    for old, new in zip(before['rows'], after['rows'], strict=True):
        if any(old[key] != new[key] for key in identity):
            raise ValueError('중단 전후에 같은 예보·관측 날짜와 조치가 필요합니다.')
        if any(old.get(key) != new.get(key) for key in OUTCOME):
            changed.append(dict(before=old, after=new,
                                direct=_paused(saved['before'], old) != _paused(saved['after'], new)))
    before_actions, after_actions = _summaries(before['rows']), _summaries(after['rows'])
    return dict(before=_metrics(before), after=_metrics(after), changed=changed, runs={'중단 변경 전': before, '중단 변경 후': after},
                actions=[dict(action=key, before=metrics, after=after_actions[key]) for key, metrics in before_actions.items()],
                observed_high_days=before['observed_high_days'], closures=saved)
