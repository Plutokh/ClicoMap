"""Ground a per-action rule review in the already saved policy scenario."""
from datetime import date
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.planning.regional_forecast_focus import METHODS
from clicomap.reporting import forecast_action_rule_replay as replay
from clicomap.reporting.forecast_vote_budget import budget_domain, outcome_at_budget

from . import forecast_action_forecast_input as source_input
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
ACTION_OUTCOMES = {**MISSED_REASONS, 'responded': '대응', 'priority': '조치 우선순위'}
_FIELD = r'(?P<field>점\s*예측|예상\s*값|예측\s*상한|상한)'
_CHOICE = r'(?:\s*기준)?(?:\s*(?:으로|로|만|을|를))?'
_MID = r'(?:\s*(?:하고|이고|그리고|쓰고|적용하고)|\s*[,，])?'
_END = (r'(?:\s*(?:비교(?:해\s*줘(?:요)?|할래요)?|바꿔\s*줘(?:요)?|볼게요|보고\s*싶어(?:요)?|'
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
    if query == source_input.USE:
        delta = dict(model_mode_pending=False)
    elif query == USE_SINGLE:
        delta = dict(model_mode_pending=False, use_single=True)
    elif query == USE_AGREEMENT:
        previous = {key: val for key, val in previous.items() if key != 'action_models'}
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
    elif 'action_models' in previous and query in (source_input.SKILL, '경보 성능도 비교해줘'):
        delta = dict(view='skill')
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
        status, vote, options = resolve_vote(doc, {key: val for key, val in previous.items() if key != 'vote_budget'})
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
        rules = scope['rules']
        saved_rules = doc['policy_replay']['request']['rules']
        if action_models is not None and scope.get('model_mode_pending'):
            return ('prompt', '조치마다 지정한 예보와 예보 합의 중 어느 방식을 사용할까요?',
                    (source_input.USE, USE_AGREEMENT))
        if action_models is not None and len(saved_rules) == 1 and saved_rules[0] in replay.COMMON:
            rules = {**dict.fromkeys(keys, saved_rules[0]), **rules}
        if set(rules) - set(keys) or (action_models is not None and set(action_models) - set(keys)):
            names = ' · '.join(RESPONSE_ACTIONS[key] for key in keys)
            raise ValueError(f'현재 시행안의 {names}에 사용할 경보 기준을 알려주세요.')
        missing = next((key for key in keys if key not in rules), None)
        if missing:
            name = RESPONSE_ACTIONS[missing]
            return 'prompt', f'{name}에는 어느 경보 기준을 사용할까요?', tuple(
                f'{name} {RESPONSE_RULES[key]}' for key in replay.COMMON)
        if action_models is None:
            models, required, prompt = _selection(doc, scope, previous, plan_id)
            if prompt:
                return 'prompt', *prompt
        else:
            available = replay.available_models(doc, plan_id)
            missing_model = next((key for key in keys if action_models.get(key) not in available), None)
            if missing_model:
                return 'prompt', f'{RESPONSE_ACTIONS[missing_model]}에 사용할 저장 예보를 골라 주세요.', tuple(
                    source_input.choice_label(missing_model, replay.short_model(model)) for model in available)
            models = list(dict.fromkeys(action_models[key] for key in keys))
            required = 1
        result = replay.review(doc, models=models, required=required, rules=rules, plan=plan_id, action_models=action_models)
        if scope['view'] == 'skill' and action_models is not None:
            return 'skill', dict(result=result), ()
        if scope['view'] == 'budget':
            return _budget(result, scope['budget'])
        if scope['view'] == 'dates':
            settings = scope.get('budget', {})
            if settings.get('mode') == 'fixed':
                amount, prompt = _checked_amount(result, settings)
                if prompt:
                    return 'prompt', *prompt
                if amount != result['budget']:
                    result = replay.review(doc, models=models, required=required, rules=rules,
                                           plan=plan_id, amount=amount, action_models=action_models)
            references = [key for key in result['variants'] if key != replay.CUSTOM]
            reference = scope.get('reference')
            if reference not in references:
                reference = result['base_rule'] if result['base_rule'] in references else references[0]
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
        change = '추가됐습니다' if after['status'] == 'responded' else '빠졌습니다'
        lines.append(f'{RESPONSE_ACTIONS[action]} 조치가 {change}. 발동 기준은 {evidence["trigger"]}입니다. '
                     f'공통에서 조치별로 바꾸면 {date_signal(before)} → {date_signal(after)}입니다. '
                     + (reason + '.' if cause in ('budget', 'release') else f'미대응 판정은 {reason}입니다.'))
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


def summarize(doc, choice):
    status, value, _ = resolve(doc, choice)
    if status == 'prompt':
        return value
    if status == 'skill':
        evidence = value['result']['variants'][replay.CUSTOM]['threshold_evidence']
        return '운영일의 경보 성능을 비교했습니다. ' + ' '.join(
            f'{RESPONSE_ACTIONS[key]}는 실측 기준일 {row["high"]}일 중 {row["caught"]}일을 잡았고 '
            f'기준 밖 경보는 {row["false_alarms"]}일입니다.' for key, row in evidence.items())
    if status == 'budget':
        methods = value['budget']['methods']
        configured = '조치별 예보' if value['result']['action_models'] is not None else '조치별 기준'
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
        configured = '조치별 예보' if result['action_models'] is not None else '조치별 기준'
        return (f'같은 예산 {result["budget"]:,}원에서 {reference} 대신 {configured}를 적용하면 '
                f'{len(rows)}일의 조치가 달라집니다. 그중 관측 고농도일은 {sum(row["event"] for row in rows)}일입니다.')
    stats = value['variants'][replay.CUSTOM]['stats']
    configured = '조치별 예보' if value['action_models'] is not None else '조치별 기준'
    return (f'같은 예산 {value["budget"]:,}원에서 {configured}로 고농도일 {stats["events_served"]}일, 평상시 '
            f'{stats["non_events_served"]}일에 대응합니다. 집행액은 {stats["spent_krw"]:,}원입니다. '
            '결과에서 공통 적용 방식과 비교할 수 있습니다.')
