"""Ground a per-action rule review in the already saved policy scenario."""
from datetime import date
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.planning.regional_forecast_focus import METHODS
from clicomap.reporting import forecast_action_rule_replay as replay
from clicomap.reporting.forecast_vote_budget import budget_domain, outcome_at_budget

from . import forecast_action_clock_input as clock_input
from . import forecast_action_forecast_input as source_input
from . import forecast_advance_input as advance_input
from .forecast_policy_budget_question import CONFIRM_LAST, CONFIRM_SHARED
from .forecast_replay_diagnostics import MISSED_REASONS
from .forecast_replay_actions import ACTION_PATTERN
from .forecast_vote_budget_question import requested as requested_budget
from .forecast_vote_question import _names, resolve as resolve_vote


OPEN = '조치별 경보 기준 비교'
BACK = '이전 대응 결과 보기'
SUMMARY = '대응·비용 비교'
MINIMUM = '조치별 기준의 최소 예산'
USE_SINGLE = '단독 예보 사용'
USE_AGREEMENT = '예보 합의 사용'
DATES = {'point': '공통 점예측과 달라진 날', 'upper': '공통 상한과 달라진 날'}
DATE_LIST = '바뀐 날짜 목록'
_DATE = re.compile(
    r'(?:(?:그럼|그러면)\s+)?(?:(?P<year>\d{4})(?:\s*년\s*|[./-]))?'
    r'(?P<month>\d{1,2})(?:\s*월\s*|[./-])(?P<day>\d{1,2})\s*일?'
    r'(?:\s*(?:에는|에|은|는|의|만))?\s*'
    r'(?:왜\s*(?:달라졌|바뀌었|빠졌|추가됐|대응했)(?:어(?:요)?|나요|죠)|'
    r'(?:날짜\s*)?(?:근거|이유)(?:를)?\s*(?:보여\s*줘(?:요)?|보기|알려\s*줘(?:요)?)?|'
    r'확인해\s*줘(?:요)?)?[?!.]?'
)
_NOTICE_DATE_INTENT = re.compile(r'\s+(?:예보|모델)\s*별(?:로)?\s*(?:판정|근거|이유)(?:를|을)?'
                                 r'\s*(?:비교(?:해\s*줘(?:요)?)?|보여\s*줘(?:요)?|보기|알려\s*줘(?:요)?)?[.!?]?$')
ACTION_OUTCOMES = {**MISSED_REASONS, 'responded': '대응', 'priority': '조치 우선순위'}
_FIELD = r'(?P<field>점\s*예측|예상\s*값|예측\s*상한|상한)'
_CHOICE = r'(?:\s*기준)?(?:\s*(?:으로|로|만|을|를))?'
_MID = r'(?:\s*(?:하고|이고|그리고|쓰고|적용하고)|\s*[,，])?'
_END = (r'(?:\s*(?:비교(?:해\s*줘(?:요)?|할래요)?|바꿔\s*줘(?:요)?|바꾸면\s*어때(?:요)?|볼게요|보고\s*싶어(?:요)?|'
        r'써\s*줘(?:요)?|적용해\s*줘(?:요)?))?[?!.]?')


def _model(text):
    selected = re.fullmatch(r'(?:예보\s*(?:는|를)\s*)?(.+?)\s*(?:으로|로)', text)
    if selected:
        names, unknown = _names(selected[1])
        if len(names) == 1 and not unknown:
            return names[0]
    return None


def _assignments(text, *, active=False):
    hits = list(ACTION_PATTERN.finditer(text))
    if not hits or not re.search(_FIELD, text):
        return None
    head = rf'\s*(?:은|는|을|를)?\s*{_FIELD}'
    grounded = sum(re.match(head, text[hit.end():]) is not None for hit in hits)
    if not grounded or (not active and len(hits) > 1 and grounded < 2):
        return None
    prefix = text[:hits[0].start()].strip(' ,，')
    selected = _model(prefix)
    if prefix and prefix not in ('그럼', '그러면', '같은 예산에서') and selected is None:
        return {}
    rules = {}
    for i, hit in enumerate(hits):
        more = i + 1 < len(hits)
        end = hits[i+1].start() if more else len(text)
        found = re.fullmatch(rf'\s*(?:은|는|을|를)?\s*{_FIELD}{_CHOICE}{_MID if more else _END}\s*',
                             text[hit.end():end])
        if not found:
            return {}
        field = 'upper' if '상한' in found['field'] else 'point'
        if hit.lastgroup in rules and rules[hit.lastgroup] != field:
            return {}
        rules[hit.lastgroup] = field
    return dict(rules=rules, **({'model': selected} if selected else {}))


def _date_scope(match):
    year, month, day = match.group('year', 'month', 'day')
    try:
        chosen = date(int(year or 2000), int(month), int(day))
    except ValueError:
        return dict(view='dates', issue='달력에 있는 날짜로 다시 알려주세요. 예를 들어 2026-03-28처럼 적을 수 있습니다.')
    return dict(view='dates', focus_date=chosen.isoformat() if year else chosen.isoformat()[5:], issue=None)


def _notice_date(query):
    if not (intent := _NOTICE_DATE_INTENT.search(query)):
        return None
    identity = query[:intent.start()].strip()
    actions = list(ACTION_PATTERN.finditer(identity))
    if len(actions) > 1:
        return dict(issue='날짜별 판단을 비교할 조치를 한 가지 골라 주세요.')
    action = actions[0] if actions else None
    if action:
        identity = (identity[:action.start()] + re.sub(r'^(?:은|는|의|를|을)', '', identity[action.end():])).strip()
    if not (day := _DATE.fullmatch(identity)):
        return dict(issue='예보별 판단을 비교할 시행일을 알려주세요. 예를 들어 “4월 4일 도로 살수 예보별 근거 보기”처럼 적을 수 있습니다.')
    scope = _date_scope(day)
    return dict(issue=scope['issue'], focus_date=scope.get('focus_date'), notice_focus_action=action.lastgroup if action else None)


def date_signal(side):
    if side['votes'] is not None:
        return f'{RESPONSE_RULES[side["field"]]} 동의 {side["votes"]}개 (필요 {side["required"]}개)'
    return f'{RESPONSE_RULES[side["field"]]} {side["forecast"]:.6g}µg/m³'


def requested(text, choice):
    previous = (choice or {}).get('action_rule_review')
    root = choice.get('previous_choice') if previous else choice
    query = text.strip()
    if re.search(r'새\s*질문|처음부터|다른\s*정책', query):
        return None
    previous = previous or {}
    has_revision = 'advance' in previous and (advance_input.revision_input.header(query) or advance_input.refund_input.requested(query)
                                              or advance_input.payout_input.requested(query) or query == advance_input.payout_input.CLEAR
                                              or advance_input.notice_input.requested(query, previous['advance'].get('notice_query'))
                                              or advance_input.notice_search_input.requested(query, previous['advance'].get('notice_search_query'))
                                              or advance_input.notice_search_input.compares_models(query)
                                              or (previous['advance'].get('notice_search_query')
                                                  and (advance_input.notice_search_input.asks_diagnosis(query)
                                                       or advance_input.notice_search_input.budget_probe(query)))
                                              or query in (advance_input.notice_search_input.BASELINE,
                                                           advance_input.notice_search_input.BUDGET_BACK))
    if 'action_clocks' in previous and (query == advance_input.OPEN or previous.get('view') == 'advance' or has_revision):
        advance = advance_input.requested(query, previous)
        if advance is None and previous.get('advance', {}).get('notice_query') and (detail := _notice_date(query)):
            advance = {**previous['advance'], 'notice_models': True, 'notice_search_query': None,
                       'focus_date': None, 'notice_focus_action': None, **detail}
        if advance is None and (match := _DATE.fullmatch(query)):
            date_scope = _date_scope(match)
            advance = {**previous['advance'], 'issue': date_scope['issue'],
                       'focus_date': date_scope.get('focus_date'), 'notice_focus_action': None, 'notice_search_query': None}
        if advance is not None:
            settings = {**previous, 'view': 'advance', 'issue': None, 'advance': advance}
            return dict(action_rule_review=settings, previous_choice=root)
    clock = clock_input.requested(query)
    if query == clock_input.OPEN or clock is not None:
        settings = {**previous, 'view': 'summary', 'focus_date': None, 'issue': None}
        settings.setdefault('rules', {})
        settings.setdefault('action_clocks', {})
        if clock is not None:
            clocks, early = clock
            if not clocks:
                settings['issue'] = '각 조치에 마지막으로 쓸 관측일을 전날 또는 이틀 전 중 하나로 알려주세요.'
            else:
                settings['action_clocks'] = {**settings['action_clocks'], **clocks}
                settings['early_commitment'] = early or settings.get('early_commitment', False)
                if early:
                    settings['confirm_service_date'] = False
        return dict(action_rule_review=settings, previous_choice=root)
    if query == source_input.OPEN:
        settings = {**previous, 'action_models': previous.get('action_models', {}), 'view': 'summary', 'issue': None}
        settings.setdefault('rules', {})
        return dict(action_rule_review=settings, previous_choice=root)
    models = source_input.requested(query, active='action_models' in previous)
    if models is not None:
        settings = {**previous, 'issue': None}
        settings.setdefault('rules', {})
        settings.setdefault('view', 'summary')
        settings.setdefault('action_models', {})
        if models:
            settings['action_models'] = {**previous.get('action_models', {}), **models}
        else:
            settings['issue'] = '각 조치에 사용할 예보 이름을 하나씩 알려주세요.'
        return dict(action_rule_review=settings, previous_choice=root)
    if query in (OPEN, '조치별 기준 비교'):
        return dict(action_rule_review=previous or dict(rules={}, view='summary'), previous_choice=root)
    delta = _assignments(query, active=bool(previous))
    if delta is not None:
        if not delta:
            settings = {**previous, 'issue': '각 조치에 사용할 기준을 한 가지씩 알려주세요. 예산·기간을 바꾸려면 이어서 말씀해 주세요.'}
        else:
            settings = {**previous, **delta, 'rules': {**previous.get('rules', {}), **delta['rules']}, 'issue': None}
            settings.setdefault('view', 'summary')
        return dict(action_rule_review=settings, previous_choice=root)
    if not previous:
        return None
    delta = None
    if query == clock_input.USE_SERVICE_DATE and 'action_clocks' in previous:
        delta = dict(confirm_service_date=True, issue=None)
    elif query == clock_input.COMMITMENT and 'action_clocks' in previous:
        delta = dict(confirm_service_date=False, explain_commitment=True, issue=None)
    elif query == source_input.USE:
        delta = dict(model_mode_pending=False)
    elif query == USE_SINGLE:
        delta = dict(model_mode_pending=False, use_single=True)
    elif query == USE_AGREEMENT:
        previous = {key: val for key, val in previous.items() if key not in ('action_models', 'action_clocks', 'advance')}
        delta = dict(model_mode_pending=False, use_single=False, model=None, view='summary')
    elif query == SUMMARY:
        delta = dict(view='summary', issue=None)
    elif query in DATES.values() or re.fullmatch(r'(?:어떤\s*)?날(?:짜)?(?:이|가)?\s*(?:달라져|바뀌어)(?:요)?[?!.]?', query):
        reference = next((key for key, label in DATES.items() if query == label), previous.get('reference'))
        delta = dict(view='dates', reference=reference, focus_date=None, issue=None)
    elif query == DATE_LIST:
        delta = dict(view='dates', focus_date=None, issue=None)
    elif match := _DATE.fullmatch(query):
        delta = _date_scope(match)
    elif ('action_models' in previous or 'action_clocks' in previous) and query in (source_input.SKILL, '경보 성능도 비교해줘'):
        delta = dict(view='skill', issue=None)
    elif 'action_clocks' in previous and query in (clock_input.ACCURACY, '예측 오차도 비교해줘', '오차와 예측구간도 보여줘'):
        delta = dict(view='accuracy', issue=None)
    elif 'action_clocks' in previous and query in clock_input.REFERENCES:
        delta = dict(view='dates', reference=clock_input.REFERENCES[query], focus_date=None, issue=None)
    elif 'action_models' in previous and (source := source_input.reference(query)):
        delta = dict(view='dates', reference=source, focus_date=None, issue=None)
    elif query == MINIMUM:
        delta = dict(view='budget', budget={**previous.get('budget', {}), 'mode': 'minimum'})
    elif query.startswith('예보') and (model := _model(query)):
        delta = dict(model=model, model_mode_pending=False, use_single=True)
    elif budget := requested_budget(query, previous.get('budget')):
        if not budget.get('trace') and budget.get('amount', {}).get('reference') != 'agreement_minimum':
            delta = dict(view='budget', budget=budget)
    if delta is None:
        return None
    return dict(action_rule_review={**previous, **delta}, previous_choice=root)


def _selection(doc, scope, previous, plan):
    available = list(dict.fromkeys(row['model'] for row in doc['policy_replay']['scenarios'] if row.get('plan_id') == plan))
    chosen = scope.get('model')
    if scope.get('model_mode_pending'):
        return None, None, ('단독 예보와 예보 합의가 함께 적혀 있습니다. 이 비교에는 어느 쪽을 사용할까요?',
                            (USE_SINGLE, USE_AGREEMENT))
    if chosen in available:
        return [chosen], 1, None
    if not chosen and not scope.get('use_single') and previous.get('forecast_vote'):
        agreement = {key: val for key, val in previous.items() if key not in ('vote_budget', 'vote_episode_goal')}
        status, vote, options = resolve_vote(doc, agreement)
        if status == 'result':
            return vote['models'], vote['required'], None
        if len(available) == 1:
            return None, None, ('현재 저장된 예보가 하나입니다. 이 예보만 쓰거나 예보 방법을 추가해 주세요.',
                                (USE_SINGLE,))
        return None, None, (vote, options)
    if not chosen and len(available) == 1:
        return available, 1, None
    choices = tuple(f'예보는 {METHODS[key].split("·", 1)[0].strip().removeprefix("지역별 PM ").removeprefix("6지역 PM ")}로'
                    for key in available)
    return None, None, ('같은 조건으로 비교할 예보 하나를 골라 주세요.', choices)


def resolve(doc, choice):
    scope = choice['action_rule_review']
    previous = choice.get('previous_choice') or {}
    plan_id = previous.get('budget_plan')
    if scope.get('issue'):
        return 'prompt', scope['issue'], ()
    try:
        plan_id, *_ = replay._plan(doc, plan_id)
        keys = replay.action_keys(doc, plan_id)
        if len(keys) < 2:
            raise ValueError('조치별 기준을 비교하려면 조치 두 개 이상을 같은 시행안에 넣어 주세요.')
        action_models = scope.get('action_models')
        action_clocks = scope.get('action_clocks')
        rules = scope['rules']
        saved_rules = doc['policy_replay']['request']['rules']
        if action_clocks is not None and scope.get('early_commitment') and not scope.get('confirm_service_date'):
            if scope.get('explain_commitment'):
                return 'prompt', clock_input.COMMITMENT_NOTE, (clock_input.USE_SERVICE_DATE,)
            return 'prompt', clock_input.REQUEST_SCOPE, (clock_input.USE_SERVICE_DATE, clock_input.COMMITMENT)
        if action_models is not None and scope.get('model_mode_pending') and action_clocks is None:
            return ('prompt', '조치마다 지정한 예보와 예보 합의 중 어느 방식을 사용할까요?',
                    (source_input.USE, USE_AGREEMENT))
        if (action_models is not None or action_clocks is not None) and len(saved_rules) == 1 and saved_rules[0] in replay.COMMON:
            rules = {**dict.fromkeys(keys, saved_rules[0]), **rules}
        if set(rules) - set(keys) or (action_models is not None and set(action_models) - set(keys)):
            names = ' · '.join(RESPONSE_ACTIONS[key] for key in keys)
            raise ValueError(f'현재 시행안의 {names}에 사용할 경보 기준을 알려주세요.')
        if action_clocks is not None:
            if set(action_clocks) - set(keys):
                raise ValueError('현재 시행안에 포함된 조치의 관측 시점만 지정해 주세요.')
            missing_clock = next((key for key in keys if key not in action_clocks), None)
            if missing_clock:
                name = RESPONSE_ACTIONS[missing_clock]
                return 'prompt', f'{name}에는 어느 날까지의 관측을 사용할까요?', tuple(
                    clock_input.choice(missing_clock, horizon) for horizon in replay.CLOCK_REFERENCE)
        missing = next((key for key in keys if key not in rules), None)
        if missing:
            name = RESPONSE_ACTIONS[missing]
            return 'prompt', f'{name}에는 어느 경보 기준을 사용할까요?', tuple(
                f'{name} {RESPONSE_RULES[key]}' for key in replay.COMMON)
        if action_clocks is not None and action_models is None:
            available = replay.available_clock_models(doc, plan_id)
            selected = scope.get('model')
            if selected not in available:
                if len(available) != 1 or previous.get('forecast_vote') or selected:
                    if not available:
                        text = '이 시행안에는 두 관측 시점에 공통인 예보가 없습니다. 예보를 추가해 주세요.'
                    elif selected:
                        text = '지정한 예보는 두 관측 시점에 공통으로 보관되어 있지 않습니다. 아래 예보에서 골라 주세요.'
                    elif previous.get('forecast_vote'):
                        text = '두 관측 시점 비교에 사용할 단독 예보를 골라 주세요.'
                    else:
                        text = '두 관측 시점에 공통인 예보를 골라 주세요.'
                    return 'prompt', text, tuple(f'예보는 {replay.short_model(model)}로' for model in available)
                selected, = available
            action_models = dict.fromkeys(keys, selected)
            models, required = [selected], 1
        elif action_models is None:
            models, required, prompt = _selection(doc, scope, previous, plan_id)
            if prompt:
                return 'prompt', *prompt
        else:
            available = (replay.available_clock_models(doc, plan_id) if action_clocks is not None
                         else replay.available_models(doc, plan_id))
            missing_model = next((key for key in keys if action_models.get(key) not in available), None)
            if missing_model:
                return 'prompt', f'{RESPONSE_ACTIONS[missing_model]}에 사용할 저장 예보를 골라 주세요.', tuple(
                    source_input.choice_label(missing_model, replay.short_model(model)) for model in available)
            models = list(dict.fromkeys(action_models[key] for key in keys))
            required = 1
        request = dict(models=models, required=required, rules=rules, plan=plan_id, action_models=action_models,
                       action_clocks=action_clocks)
        result = replay.review(doc, **request)
        if scope['view'] == 'advance' and action_clocks is not None:
            status, value, options = advance_input.resolve(doc, result, scope['advance'], _checked_amount)
            if status == 'advance':
                value = dict(value, implementation_base=result)
            return status, value, options
        if scope['view'] == 'skill' and action_models is not None:
            return 'skill', dict(result=result), ()
        if scope['view'] == 'accuracy' and action_clocks is not None:
            return 'accuracy', dict(result=result), ()
        if scope['view'] == 'budget':
            return _budget(result, scope['budget'])
        if scope['view'] == 'dates':
            settings = scope.get('budget', {})
            if settings.get('mode') == 'fixed':
                amount, prompt = _checked_amount(result, settings)
                if prompt:
                    return 'prompt', *prompt
                if amount != result['budget']:
                    result = replay.review(doc, amount=amount, **request)
            references = [key for key in result['variants'] if key != replay.CUSTOM]
            reference = scope.get('reference')
            if reference not in references:
                reference = result['clock_reference'] or (result['base_rule'] if result['base_rule'] in references else references[0])
            return _dates(result, reference, scope.get('focus_date'))
        return 'summary', result, ()
    except ValueError as exc:
        return 'prompt', str(exc), ()


def _dates(result, reference, focus):
    rows = replay.changed_dates(result, reference)
    details = dict(result=result, reference=reference, rows=rows)
    if not focus:
        return 'dates', details, ()
    matches = [day for day in result['variants'][reference]['daily']
               if day['date'] == focus or day['date'][5:] == focus]
    if not matches:
        return 'prompt', f'{focus}의 비교에 필요한 관측·보관 예보가 없습니다. 같은 분석의 다른 날짜를 알려주세요.', (DATE_LIST,)
    if len(matches) > 1:
        return ('prompt', '여러 해에 해당 날짜가 있습니다. 확인할 날짜를 골라 주세요.',
                tuple(f'{day["date"]} 근거 보기' for day in matches))
    day, = matches
    return 'dates', {**details, 'focus': day, 'rows': [row for row in rows if row['date'] == day['date']]}, ()


def _date_answer(value):
    day = value['focus']
    result = value['result']
    prefix = f'{day["date"]} 실측 PM2.5는 {day["observed"]:.2f}µg/m³입니다.'
    if not value['rows']:
        return f'{prefix} 같은 예산에서 시행한 조치가 같습니다.'
    row, = value['rows']
    lines = [prefix]
    for action in result['actions']:
        evidence = replay.date_evidence(result, value['reference'], row, action)
        if not evidence['changed']:
            continue
        before, after = evidence['before'], evidence['after']
        cause = evidence['cause']
        side = before if before['status'] == cause else after
        reason = ACTION_OUTCOMES[cause]
        if cause in ('budget', 'release'):
            reason = f'집행 가능액 {side["available"]:,}원이 하루 비용 {evidence["cost"]:,}원보다 적었습니다'
        if cause == 'daily_limit':
            reason = f'당일 한도 잔액 {side["daily_available"]:,}원이 하루 비용 {evidence["cost"]:,}원보다 적었습니다'
        change = '추가됐습니다' if after['status'] == 'responded' else '빠졌습니다'
        clocks = (f'마지막 관측은 {before["as_of"]} → {after["as_of"]}입니다. '
                  if result.get('action_clocks') is not None else '')
        lines.append(f'{RESPONSE_ACTIONS[action]} 조치가 {change}. 발동 기준은 {evidence["trigger"]}입니다. '
                     f'공통에서 조치별로 바꾸면 {date_signal(before)} → {date_signal(after)}입니다. '
                     + clocks
                     + (reason + '.' if cause in ('budget', 'release', 'daily_limit') else f'미대응 판정은 {reason}입니다.'))
    return ' '.join(lines)


def _checked_amount(result, settings):
    request = result['budget_request']
    floor, cap, final = budget_domain(request)
    amount = settings.get('amount', {})
    current = None
    if settings['mode'] == 'fixed':
        current = cap if amount.get('reference') == 'cap' else amount.get('amount')
        if type(current) is not int or not floor <= current <= cap:
            return None, (f'{floor:,}원부터 {cap:,}원 사이에서 같은 예산을 지정해 주세요.', ())
    if floor != cap and current != cap:
        if request.get('funding') and not settings.get('confirm_funding'):
            return None, ('전용 재원과 앞선 지급을 유지하고 공통 예산만 조정할까요?', (CONFIRM_SHARED,))
        if final and not request.get('funding') and not settings.get('confirm_last'):
            return None, ('앞선 지급액과 지급일을 유지하고 마지막 지급액만 조정할까요?', (CONFIRM_LAST,))
    return current, None


def _budget(result, settings):
    target, ordinary = settings.get('target'), settings.get('max_ordinary')
    if target is None and (settings['mode'] == 'minimum' or settings.get('needs_target')):
        return 'prompt', '고농도일 최소 대응일을 알려주세요. “고농도일 5일 이상, 평상시 최대 12일”처럼 적을 수 있습니다.', ()
    current, prompt = _checked_amount(result, settings)
    if prompt:
        return 'prompt', *prompt
    value = replay.budget_review(result, target if target is not None else 0, ordinary)
    value['target'] = target
    return 'budget', dict(result=result, budget=value, current=current), ()


def configured_label(result):
    if result['action_clocks'] is not None:
        return '조치별 관측 시점'
    return '조치별 예보' if result['action_models'] is not None else '조치별 기준'


def summarize(doc, choice, *, resolver=None):
    status, value, _ = (resolve if resolver is None else resolver)(doc, choice)
    if status == 'prompt':
        return value
    if status == 'advance':
        return advance_input.summarize(value)
    if status == 'skill':
        evidence = value['result']['variants'][replay.CUSTOM]['threshold_evidence']
        return '운영일의 경보 성능을 비교했습니다. ' + ' '.join(
            f'{RESPONSE_ACTIONS[key]}는 실측 기준일 {row["high"]}일 중 {row["caught"]}일을 잡았고 '
            f'기준 밖 경보는 {row["false_alarms"]}일입니다.' for key, row in evidence.items())
    if status == 'accuracy':
        return '같은 운영일의 실측을 기준으로 점예측 오차와 예측구간 점수를 비교했습니다. 두 값 모두 낮을수록 좋습니다.'
    if status == 'budget':
        methods = value['budget']['methods']
        configured = configured_label(value['result'])
        custom = methods[replay.CUSTOM]
        if (amount := value['current']) is not None:
            outcome = outcome_at_budget(custom, amount)
            return (f'{amount:,}원에서 {configured}로 고농도일 {outcome.events}일, 평상시 {outcome.ordinary}일에 '
                    f'대응하며 집행액은 {outcome.spent:,}원입니다. 결과에서 공통 기준과 비교할 수 있습니다.')
        spans = custom['intervals']
        if not spans:
            return f'현재 범위에서 {configured}로 목표를 충족하는 예산을 찾지 못했습니다. 공통 적용 결과도 확인할 수 있습니다.'
        minima = [row['intervals'][0][0] for key, row in methods.items() if key != replay.CUSTOM and row['intervals']]
        comparison = f'공통 적용 방식 중 최소는 {min(minima):,}원입니다.' if minima else '공통 적용 방식은 이 범위에서 목표를 충족하지 못했습니다.'
        return f'{configured}의 최소 예산은 {spans[0][0]:,}원입니다. {comparison}'
    if status == 'dates':
        if 'focus' in value:
            return _date_answer(value)
        rows = value['rows']
        result = value['result']
        reference = result['variants'][value['reference']]['label']
        configured = configured_label(result)
        return (f'같은 예산 {result["budget"]:,}원에서 {reference} 대신 {configured}를 적용하면 '
                f'{len(rows)}일의 조치가 달라집니다. 그중 관측 고농도일은 {sum(row["event"] for row in rows)}일입니다.')
    stats = value['variants'][replay.CUSTOM]['stats']
    configured = configured_label(value)
    if value['action_clocks'] is not None:
        return (f'{value["variants"][replay.CUSTOM]["label"]}까지 사용하면, 같은 예산 {value["budget"]:,}원에서 '
                f'고농도일 {stats["events_served"]}일과 평상시 {stats["non_events_served"]}일에 대응합니다. '
                f'{clock_input.SCOPE}')
    return (f'같은 예산 {value["budget"]:,}원에서 {configured}로 고농도일 {stats["events_served"]}일, 평상시 '
            f'{stats["non_events_served"]}일에 대응합니다. 집행액은 {stats["spent_krw"]:,}원입니다. '
            '결과에서 공통 적용 방식과 비교할 수 있습니다.')
