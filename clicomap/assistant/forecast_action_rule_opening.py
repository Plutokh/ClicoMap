"""Separate grounded action fields and budget goals from an operating request."""
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES

from . import forecast_action_clock_input as clock_input, forecast_action_forecast_input as source_input
from . import forecast_advance_input as advance_input
from .forecast_action_rule_question import _assignments, _model
from .forecast_replay_actions import ACTION_PATTERN
from .forecast_vote_budget_question import requested as requested_budget


_SEPARATOR = re.compile(r'(?:[,，](?![0-9])|(?<![0-9])[,，]|[;；\r\n]+|(?<=[.!?。！？])\s+)')
_QUOTED = re.compile(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’|「[^」\n]*」')
_VALUE = r'점\s*예측|예상\s*값|(?:예측\s*(?:범위\s*)?)?상한|(?:예측\s*(?:범위\s*)?)?하한|확률'
_HEAD = re.compile(rf'\s*(?:은|는|을|를)?\s*(?:{_VALUE})')
_MINIMUM = re.compile(r'최소\s*(?:총\s*)?예산')
_TITLE = re.compile(r'^조치별(?:로|\s*(?:경보\s*)?기준(?:은|을)?\s*[:：]?)\s*')
_CURRENT_ACTIONS = '현재 시행안의 조치만 볼게요'


def _segments(text):
    masked = _QUOTED.sub(lambda match: ' ' * len(match[0]), text)
    start = 0
    for separator in _SEPARATOR.finditer(masked):
        yield text[start:separator.start()], masked[start:separator.start()], text[separator.start():separator.end()]
        start = separator.end()
    yield text[start:], masked[start:], ''


def _goal(text):
    if _MINIMUM.search(text):
        value = requested_budget(text, None)
        if value and value['mode'] == 'minimum':
            return value
    return None


def split_opening(text):
    advance, policy_text = advance_input.split_opening(text, _segments(text))
    rules, blocked, models = {}, set(), set()
    action_models, model_conflicts = {}, set()
    action_clocks, clock_conflicts = {}, set()
    clock_requested = early_commitment = False
    goals, remainder = [], []
    for raw, unquoted, separator in _segments(policy_text):
        clause = _TITLE.sub('', unquoted.strip().rstrip('。！？'))
        parsed = _assignments(clause, active=True) if clause else None
        anchors = {item.lastgroup for item in ACTION_PATTERN.finditer(clause)
                   if _HEAD.match(clause[item.end():])}
        model_options = source_input.requested(clause, active=True) if clause else None
        clock_options = clock_input.requested(clause)
        if clock_options is not None:
            clock_requested = True
            clocks, early = clock_options
            early_commitment |= early
            if not clocks:
                clock_conflicts.update(match.lastgroup for match in ACTION_PATTERN.finditer(clause))
            for key, horizon in clocks.items():
                if key in action_clocks and action_clocks[key] != horizon:
                    clock_conflicts.add(key)
                action_clocks[key] = horizon
        elif model_options:
            for key, model in model_options.items():
                if key in action_models and action_models[key] != model:
                    model_conflicts.add(key)
                action_models[key] = model
        elif parsed:
            for key, value in parsed['rules'].items():
                if key in rules and rules[key] != value:
                    blocked.add(key)
                rules[key] = value
            if parsed.get('model'):
                models.add(parsed['model'])
        elif anchors:
            blocked.update(anchors)
            # Preserve the surrounding operating text and any numeric trigger.
            remainder.append((re.sub(_VALUE, ' ', raw), separator, None))
        else:
            budget = _goal(clause)
            suspected = _MINIMUM.search(clause) and re.match(r'(?:합의\s*방식(?:으로|에서|의)\s*)?(?:최소|고농도일)', clause)
            goal = (clause.rstrip('?.!'), budget) if budget or suspected else None
            if goal:
                goals.append(goal)
            remainder.append((raw, separator, goal))
    if not (rules or blocked or action_models or clock_requested or advance):
        return None, text
    draft = dict(question=text, rules={key: val for key, val in rules.items() if key not in blocked},
                 blocked=sorted(blocked), view='summary')
    if action_models:
        draft['action_models'] = {key: value for key, value in action_models.items() if key not in model_conflicts}
    if clock_requested or advance:
        draft.update(action_clocks={key: val for key, val in action_clocks.items() if key not in clock_conflicts},
                     early_commitment=early_commitment and not advance)
    if advance:
        draft.update(advance=advance, view='advance')
    if len(models) == 1:
        draft['model'] = next(iter(models))
    if len(models) > 1:
        draft['model_conflict'] = True
    if goals:
        first = goals[0][1]
        if first is not None and all(value == first for _, value in goals):
            if advance:
                advance['budget'] = first
            else:
                draft.update(view='budget', budget=first)
        else:
            draft['goal_choices'] = list(dict.fromkeys(phrase for phrase, value in goals if value))
    operating = ''.join(raw + separator for raw, separator, goal in remainder if goal is None).strip(' \t\r\n,，;；')
    return draft, operating


def revise(draft, text):
    """Recognize an answer to a pending action or budget question."""
    query = text.strip()
    if 'action_clocks' in draft:
        if query == clock_input.USE_SERVICE_DATE:
            return {**draft, 'confirm_service_date': True, 'explain_commitment': False}
        if query == clock_input.COMMITMENT:
            return {**draft, 'confirm_service_date': False, 'explain_commitment': True}
        if clock := clock_input.requested(query):
            clocks, early = clock
            if clocks:
                return {**draft, 'action_clocks': {**draft['action_clocks'], **clocks},
                        'early_commitment': early or draft.get('early_commitment', False),
                        'confirm_service_date': not early and draft.get('confirm_service_date', False)}
    if 'action_models' in draft and (models := source_input.requested(query, active=True)):
        return {**draft, 'action_models': {**draft['action_models'], **models}}
    if 'goal_choices' in draft:
        goal = requested_budget(query, dict(mode='minimum', target=None, max_ordinary=None))
        if goal and goal['mode'] == 'minimum' and goal.get('target') is not None:
            changed = {key: val for key, val in draft.items() if key != 'goal_choices'}
            if 'advance' in changed:
                changed['advance'] = {**changed['advance'], 'budget': goal}
                return changed
            return {**changed, 'budget': goal, 'view': 'budget'}
    if 'advance' in draft and (advance := advance_input.requested(query, draft)) is not None:
        return {**draft, 'advance': advance}
    if query == _CURRENT_ACTIONS and (active := draft.get('allowed_actions')):
        changed = {key: val for key, val in draft.items() if key not in ('allowed_actions', 'awaiting_action')}
        for mapping in ('rules', 'action_clocks', 'action_models'):
            if mapping in changed:
                changed[mapping] = {key: val for key, val in changed[mapping].items() if key in active}
        if 'advance' in changed:
            scope = changed['advance']
            notices = advance_input.notice_input.queries(scope.get('notice_query'))
            changed['advance'] = {**scope, 'terms': {key: val for key, val in scope['terms'].items() if key in active},
                                  'changes': [row for row in scope.get('changes', ()) if row['action'] in active],
                                  'refund_delays': {key: days for key, days in scope.get('refund_delays', {}).items()
                                                    if key == 'all' or key in active},
                                  'notice_query': [row for row in notices if row['action'] in active] or None,
                                  'pending': None, 'issue': None if notices else scope.get('issue')}
        return {**changed, 'blocked': [key for key in draft['blocked'] if key in active]}
    if draft.get('model_conflict') and query.startswith('예보') and (model := _model(query)):
        return {**{key: val for key, val in draft.items() if key != 'model_conflict'}, 'model': model}
    pending = draft.get('awaiting_action')
    value = re.fullmatch(r'\s*(점\s*예측|예상\s*값|(?:예측\s*)?상한)\s*(?:기준|으로|이요|으로요)?[.!?]?', query)
    if pending and value:
        query = f'{RESPONSE_ACTIONS[pending]} {value[1]}'
    parsed = _assignments(query, active=True)
    if not parsed:
        return None
    changed = {key: val for key, val in draft.items() if key != 'awaiting_action'}
    changed['rules'] = {**draft['rules'], **parsed['rules']}
    changed['blocked'] = [key for key in draft['blocked'] if key not in parsed['rules']]
    if parsed.get('model'):
        changed['model'] = parsed['model']
        changed.pop('model_conflict', None)
    return changed


def prompt(draft, keys, allocation, common=(), costs=None, window=None):
    if len(keys) < 2 or allocation == 'alternatives':
        return '조치별 기준을 비교하려면 같은 시행안에 함께 검토할 조치 두 개 이상을 알려주세요.', ()
    advance = draft.get('advance')
    used = set(draft['rules']) | set(draft['blocked']) | set(draft.get('action_clocks', {}))
    if advance:
        used.update(advance['terms'])
        used.update(row['action'] for row in advance.get('changes', ()))
        used.update(set(advance.get('refund_delays', {})) - {'all'})
        used.update(row['action'] for row in advance_input.notice_input.queries(advance.get('notice_query')))
    if used - set(keys):
        draft['allowed_actions'] = list(keys)
        labels = ' · '.join(RESPONSE_ACTIONS[key] for key in keys)
        return f'현재 시행안에는 {labels}가 포함되어 있습니다. 이 조치들만 비교할까요?', (_CURRENT_ACTIONS,)
    if advance:
        text, options, pending = advance_input.prompt_terms(advance, keys, costs)
        advance['pending'] = pending
        if text:
            return text, options
    if 'action_clocks' in draft:
        if draft.get('early_commitment') and not draft.get('confirm_service_date'):
            if draft.get('explain_commitment'):
                return clock_input.COMMITMENT_NOTE, (clock_input.USE_SERVICE_DATE,)
            return clock_input.REQUEST_SCOPE, (clock_input.USE_SERVICE_DATE, clock_input.COMMITMENT)
        leads = {key: advance['terms'][key]['lead_days'] for key in keys} if advance else dict.fromkeys(keys, 0)
        missing = next((key for key in keys if draft['action_clocks'].get(key, 0) < max(1, leads[key])), None)
        if missing:
            return f'{RESPONSE_ACTIONS[missing]}에는 어느 날까지의 관측을 사용할까요?', tuple(
                clock_input.choice(missing, h) for h in (1, 2) if h >= leads[missing])
    if (('action_models' in draft or 'action_clocks' in draft) and not draft['rules'] and not draft['blocked']
            and len(common) == 1 and common[0] in ('point', 'upper')):
        draft['rules'] = dict.fromkeys(keys, common[0])
    key = next((key for key in keys if key not in draft['rules']), None)
    if key:
        draft['awaiting_action'] = key
        label = RESPONSE_ACTIONS[key]
        qualifier = '에 기준이 여러 개이거나 확인이 필요합니다. 어느 값을 사용할까요?' if key in draft['blocked'] else '에 어느 경보 기준을 사용할까요?'
        return label + qualifier, tuple(f'{label} {RESPONSE_RULES[rule]}' for rule in ('point', 'upper'))
    if draft.get('model_conflict'):
        return '조치별 기준을 비교할 예보 하나를 “예보는 Timestral로”와 같이 알려주세요.', ()
    if 'goal_choices' in draft:
        return '최소 예산의 목표를 한 가지로 확인해 주세요. 고농도 최소 대응일과 평상시 대응 상한을 함께 적을 수 있습니다.', tuple(draft['goal_choices'])
    if advance and (notices := advance.get('notice_query')):
        if advance.get('issue'):
            return advance['issue'], ()
        if window:
            try:
                advance_input.notice_input.resolve(notices, *window)
            except ValueError as exc:
                return str(exc), ()
    return None, ()


def choice(draft, previous, rule):
    if previous and previous.get('forecast_vote') and not previous.get('rule'):
        previous = {**previous, 'rule': rule}
    scope = {key: draft[key] for key in ('rules', 'model', 'view', 'budget', 'reference', 'use_single', 'model_mode_pending',
                                        'action_models', 'action_clocks', 'early_commitment', 'confirm_service_date', 'advance')
             if key in draft}
    if (previous and previous.get('forecast_vote') and not draft.get('resumed')
            and (draft.get('model') or 'action_models' in draft)):
        scope['model_mode_pending'] = True
    return dict(action_rule_review=scope, previous_choice=previous)


def resume(previous, fields, question, *, model_changed=False):
    """Carry rules and targets through an operating edit and recheck new payouts."""
    settings = previous['action_rule_review']
    keys = fields['action_ids']
    if len(keys) < 2 or fields.get('allocation') == 'alternatives' or settings.get('issue'):
        return None
    draft = {**settings, 'question': question, 'blocked': [], 'resumed': True,
             'rules': {key: val for key, val in settings['rules'].items() if key in keys},
             'reference_choice': previous.get('previous_choice')}
    if 'action_models' in settings:
        draft['action_models'] = {key: val for key, val in settings['action_models'].items() if key in keys}
    if 'action_clocks' in settings:
        draft['action_clocks'] = {key: val for key, val in settings['action_clocks'].items() if key in keys}
    if 'advance' in settings:
        advance = settings['advance']
        notices = advance_input.notice_input.queries(advance.get('notice_query'))
        draft['advance'] = {**advance, 'terms': {key: value for key, value in advance['terms'].items() if key in keys},
                            'changes': [row for row in advance.get('changes', ()) if row['action'] in keys],
                            'refund_delays': {key: days for key, days in advance.get('refund_delays', {}).items()
                                              if key == 'all' or key in keys},
                            'notice_query': [row for row in notices if row['action'] in keys] or None,
                            'budget': {key: val for key, val in advance['budget'].items()
                                       if key not in ('confirm_last', 'confirm_funding')},
                            'focus_date': None, 'issue': None}
    if 'budget' in settings:
        draft['budget'] = {key: val for key, val in settings['budget'].items()
                           if key not in ('confirm_last', 'confirm_funding')}
    if model_changed:
        models = fields.get('models', [])
        if len(models) == 1:
            draft.update(model=models[0], use_single=True)
        elif draft.get('model') not in models:
            draft.pop('model', None)
    return draft
