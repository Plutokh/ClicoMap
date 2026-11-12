"""Read an explicit count of forecasts that must meet a saved alert condition."""
import re

from clicomap.planning.forecast_decision import RESPONSE_RULES
from clicomap.planning.regional_forecast_focus import METHODS
from clicomap.reporting.forecast_episode_response import summarize as summarize_episodes
from clicomap.reporting.forecast_vote_episode import compare as compare_episodes
from clicomap.reporting.forecast_vote_replay import available_models, review

from . import forecast_vote_budget_question as vote_budget
from . import forecast_vote_episode_goal_question as episode_goal


START = '예보 합의 조건 비교'
BACK = '개별 예보 대응 결과로 돌아가기'
SAVED = '저장된 예보 모두 사용'
EPISODE_BACK = '고농도 흐름 전의 예산 결과 보기'
_NUMBERS = {'한': 1, '두': 2, '세': 3, '네': 4, '다섯': 5}
_COUNT = r'[0-9]{1,2}|한|두|세|네|다섯'
_ACTION = (r'(?:대응|시행)(?:해\s*줘|해\s*주세요|하면(?:\s*어때)?|했을\s*때|할까|하기|하는지\s*비교해\s*줘|'
           r'하는\s*경우(?:를\s*비교해\s*줘)?|을\s*비교해\s*줘)?[?!.]?')
_SIGNAL = (r'(?:경보(?:를)?\s*(?:내면|내는\s*날(?:에)?만)|'
           r'(?:발동\s*)?기준(?:을|에)?\s*(?:(?:충족|만족|초과)(?:할\s*때(?:만)?|하면)|넘(?:을\s*때(?:만)?|으면))|'
           r'일치(?:할\s*때(?:만)?|하면)|동의(?:할\s*때(?:만)?|하면))')


def wants_episodes(text):
    from .forecast_operation_question import episode_request

    return episode_request(text) or bool(re.search(r'합의|단독\s*예보', text) and episode_request('고농도 '+text))


def wants_episode_budget(text):
    from .forecast_operation_question import episode_budget_request

    return text == episode_goal.OPEN or episode_budget_request(text) or bool(
        re.search(r'합의|단독\s*예보', text) and episode_budget_request('고농도 '+text))


def _episode_reference(text, scope):
    from .forecast_operation_question import _UNKNOWN
    from .forecast_uncertainty_intake import models

    view = dict(scope)
    selected, _ = models(text)
    if len(selected) == 1 and not _UNKNOWN.search(text):
        view['reference_model'] = selected[0]
    elif selected or _UNKNOWN.search(text):
        view['reference_model'] = 'unknown'
    return view


def _episode_view(text, scope):
    view = dict(_episode_reference(text, scope), vote_episode=True)
    settings = scope.get('vote_budget')
    if settings and (settings['mode'] != 'fixed' or settings.get('trace')):
        kept = {key: value for key, value in settings.items() if key != 'trace'}
        view['vote_budget'] = dict(kept, mode='fixed', amount={'reference':'choose'}, needs_target=False)
    return view


def _count(value):
    return _NUMBERS[value] if value in _NUMBERS else int(value)


def _names(text):
    from .forecast_policy_replay import MODEL_TEXT

    models, unknown = [], []
    for token in re.split(r'\s*(?:[·,+/]|과|와|이랑|및|그리고)\s*', text):
        token = token.strip()
        found = next((model for model, alias in MODEL_TEXT.items()
                      if re.fullmatch(rf'(?:{alias})(?:\s*(?:예보|모델|모형))?', token, re.I)), None)
        if found:
            models.append(found)
        else:
            unknown.append(token or '빈 이름')
    return list(dict.fromkeys(models)), unknown


def _named_rule(text, *, prefix=False):
    for rule, label in RESPONSE_RULES.items():
        alias = label.replace(' ', r'\s*')
        if rule != 'point':
            alias = rf'(?:{alias}|{label.split()[-1]})'
        tail = r'\s*(?:기준)?\s*(?:으로|에서)\s*[,，]?\s*' if prefix else r'\s*(?:기준)?\s*(?:으로|이요)?[.!?]?'
        pattern = alias + tail
        found = re.match(pattern, text) if prefix else re.fullmatch(pattern, text)
        if found:
            return rule, text[found.end():]
    return None, text


def requested(text, prior=None):
    prior = prior or {}
    query = re.sub(r'^(?:(?:그럼|그러면)\s*|같은\s*조건에서\s*)+', '', text.strip())
    old = prior if prior.get('forecast_vote') else {}
    rule, remainder = _named_rule(query, prefix=True)
    if old:
        if query == episode_goal.BACK and old.get('vote_episode_goal'):
            return {key: value for key, value in old.items() if key != 'vote_episode_goal'}
        goal = episode_goal.requested(query, old.get('vote_episode_goal'), old.get('vote_budget'),
                                      opening=wants_episode_budget(query))
        if goal is not None:
            return dict(_episode_reference(query, old), vote_episode_goal=goal)
        if query == EPISODE_BACK and old.get('vote_episode'):
            return {key: value for key, value in old.items() if key != 'vote_episode'}
        if query == vote_budget.RETURN:
            return {key: value for key, value in old.items() if key not in ('vote_budget', 'vote_episode')}
        if wants_episodes(query):
            return _episode_view(query, {key: value for key, value in old.items() if key != 'vote_episode_goal'})
        if budget := vote_budget.requested(query, old.get('vote_budget')):
            view = dict(old, vote_budget=budget)
            view.pop('vote_episode_goal', None)
            if budget['mode'] != 'fixed' or budget.get('trace'):
                view.pop('vote_episode', None)
            return view
        if reference := re.fullmatch(r'단독\s*예보(?:는|를)?\s*(.+?)\s*(?:으로|로)(?:\s*비교해\s*줘)?[?!.]?', query):
            names, unknown = _names(reference[1])
            model = names[0] if len(names) == 1 and not unknown else 'unknown'
            return {**old, 'reference_model': model}
        if query == SAVED:
            return {**old, 'models': [], 'total': None, 'unknown': [], 'recheck': False}
        if match := re.fullmatch(r'(?:예보|모델)\s*선택\s*[:：]\s*(.+)', query):
            models, unknown = _names(match[1])
            return {**old, 'models': models, 'total': None, 'unknown': unknown, 'recheck': False}
        selected, _ = _named_rule(query)
        if selected:
            return {**old, 'rule': selected, 'recheck': False}
        if match := re.fullmatch(rf'(?:최소\s*)?(?P<n>{_COUNT})\s*개\s*(?:이상)?\s*(?:으로|로|이요)?[.!?]?', query):
            return {**old, 'required': _count(match['n']), 'recheck': False}
        if re.fullmatch(r'모두\s*(?:일치|충족|동의)(?:해야|로|해요)?[.!?]?', query):
            return {**old, 'required': 'all', 'recheck': False}
    base = dict(forecast_vote=True, models=old.get('models', []), total=old.get('total'), unknown=old.get('unknown', []),
                required=None, rule=rule or prior.get('rule'), budget_plan=prior.get('budget_plan'), recheck=False)
    base.update({key: old[key] for key in ('vote_budget', 'reference_model') if key in old})
    if remainder == START or re.fullmatch(r'(?:저장된\s*)?예보(?:가|들이)?\s*' + _SIGNAL + r'\s*' + _ACTION, remainder):
        return base
    match = re.fullmatch(
        rf'(?P<pool>[^.!?\n;；]{{1,180}}?)\s*(?:중|가운데)\s*(?P<n>{_COUNT}|모두)\s*'
        rf'(?:개\s*(?:이상)?)?\s*(?:가|이)?\s*{_SIGNAL}\s*{_ACTION}', remainder)
    if match:
        pool, required = match['pool'].strip(), match['n']
        base['required'] = 'all' if required == '모두' else _count(required)
        saved = re.fullmatch(rf'(?:(?:현재|저장된|선택한|연결된)\s*)?(?:예보|예측\s*모델|모델)?\s*(?P<n>{_COUNT})?\s*개?', pool)
        if saved:
            base.update(models=[], total=_count(saved['n']) if saved['n'] else None, unknown=[])
        else:
            models, unknown = _names(pool)
            if not models and not re.search(r'예보|예측\s*모델|모형', pool):
                return None
            base.update(models=models, total=None, unknown=unknown)
        return base
    if match := re.fullmatch(rf'(?:예보|예측\s*모델)\s*(?P<n>{_COUNT})\s*개\s*(?:이상)?(?:가|이)?\s*'
                            rf'{_SIGNAL}\s*{_ACTION}', remainder):
        return {**base, 'required': _count(match['n'])}
    if (re.search(r'예보|예측\s*모델', remainder) and re.search(r'일치|동의|개\s*중|개\s*이상', remainder)
            and re.search(r'대응|시행', remainder)):
        return {**base, 'recheck': True}
    return None


def _minimum_clause(text):
    if wants_episode_budget(text):
        return 'vote_episode_goal', episode_goal.requested(text, None, None, opening=True)
    if re.search(r'최소\s*(?:총\s*)?예산', text):
        goal = vote_budget.requested(text, None)
        if goal and goal['mode'] == 'minimum':
            return 'vote_budget', goal
    return None


def _compound_opening(text, separators, recognizes, *, only_episodes=False):
    if len(separators) < 2:
        return None, text
    first, last = separators[-2:]
    operating = text[:first.start()].strip()
    if not recognizes(operating):
        return None, text
    tail = (text[first.end():last.start()].strip(), text[last.end():].strip())
    for vote_text, goal_text in (tail, tail[::-1]):
        goal = _minimum_clause(goal_text)
        if not goal or only_episodes and goal[0] != 'vote_episode_goal':
            continue
        scope = requested(vote_text)
        if not scope or scope['recheck']:
            continue
        start = 0
        for separator in separators[:-1]:
            earlier = text[start:separator.start()].strip()
            previous_vote = requested(earlier)
            if _minimum_clause(earlier) or previous_vote and not previous_vote['recheck']:
                return {'recheck': True}, None
            start = separator.end()
        kind, target = goal
        if kind == 'vote_episode_goal':
            scope = _episode_reference(goal_text, scope)
        return {**scope, kind: target}, operating
    return None, text


def split_opening(text):
    """Keep complete operating, agreement, and budget clauses in the same request."""
    from .forecast_policy_replay import recognizes

    if not re.search(r'일치|동의|개\s*중|개\s*이상|예보\s*합의', text) or not recognizes(text):
        return None, text
    boundary = r'[.!?。！？;；]\s+|[\r\n]+'
    separators = list(re.finditer(boundary, text))
    scope, operating = _compound_opening(text, separators, recognizes)
    if scope is not None:
        return scope, operating
    # Conversational joins are accepted only when both clauses are independently recognized.
    if wants_episode_budget(text):
        join = r'\s*[,，]?\s+(?:그리고|이때|그때|이\s*조건으로|같은\s*조건에서)\s+|[,，]\s*(?=예보\s*[0-9]+\s*개)'
        joined = list(re.finditer(rf'{boundary}|{join}', text))
        scope, operating = _compound_opening(text, joined, recognizes, only_episodes=True)
        if scope is not None:
            return scope, operating
    for separator in reversed(separators):
        leading = text[:separator.start()].strip()
        scope = requested(text[separator.end():])
        if scope and not scope['recheck'] and recognizes(leading):
            return scope, leading
    if re.search(r'20[0-9]{2}\s*년|일당|총예산|분할\s*지급', text) and requested(text):
        return {'recheck': True}, None
    return None, text


def resolve(doc, scope):
    replay = doc['policy_replay']
    rules = replay['request']['rules']
    rule = scope['rule'] or (rules[0] if len(rules) == 1 else None)
    if scope['recheck']:
        return 'prompt', ('합의 조건과 운영 조건을 나눠 알려주세요. 합의 조건은 '
                          '“예보 4개 중 2개 이상이 경보를 내면 대응해줘”처럼 적을 수 있습니다.'), ()
    if rule not in rules:
        return 'prompt', '예보들이 어느 경보 기준을 충족해야 대응할까요?', tuple(RESPONSE_RULES[key] for key in rules)
    saved = available_models(replay, rule)
    if len(saved) < 2:
        return 'prompt', '합의를 비교하려면 예보 두 개 이상을 포함한 대응 일정을 먼저 계산해 주세요.', ()
    if scope['unknown'] or any(model not in saved for model in scope['models']):
        return 'prompt', '저장된 예보에서 다시 골라 주세요. ' + ' · '.join(METHODS[model] for model in saved), (SAVED,)
    models = scope['models'] or saved
    if scope['total'] is not None and scope['total'] != len(models):
        return 'prompt', (f'요청한 예보는 {scope["total"]}개이고 저장된 예보는 {len(saved)}개입니다. '
                          '사용할 예보 이름을 알려주거나 저장된 예보 모두를 선택해 주세요. '
                          + ' · '.join(METHODS[model] for model in saved)), (SAVED,)
    required = len(models) if scope['required'] == 'all' else scope['required']
    if type(required) is not int or not 1 <= required <= len(models) or len(models) < 2:
        choices = tuple(f'{count}개 이상' for count in range(1, len(models) + 1))
        return 'prompt', f'{len(models)}개 예보 중 몇 개 이상이 기준을 충족하면 대응할까요?', choices
    if scope.get('reference_model') not in (None, *models):
        return 'prompt', '합의에 포함한 예보 중 단독으로 비교할 예보를 골라 주세요.', tuple(
            f'단독 예보는 {METHODS[key].split("·", 1)[0].strip().removeprefix("지역별 PM ").removeprefix("6지역 PM ")}로' for key in models
        )
    try:
        result = review(doc, models=models, required=required, rule=rule, plan=scope['budget_plan'])
    except ValueError as exc:
        return 'prompt', str(exc), ()
    if 'vote_episode_goal' in scope:
        return episode_goal.resolve(doc, result, baseline(result, scope.get('reference_model')), scope['vote_episode_goal'])
    if scope.get('vote_budget'):
        return vote_budget.resolve(result, scope['vote_budget'], doc=doc, reference=baseline(result, scope.get('reference_model')))
    return 'result', result, ()


def baseline(result, preferred=None):
    if preferred in result['models']:
        return preferred
    return 'persistence' if 'persistence' in result['models'] else result['models'][0]


def summarize(doc, scope):
    status, value, _ = resolve(doc, scope)
    if status == 'prompt':
        return value
    if status == 'episode_goal':
        return episode_goal.summarize(value)
    preferred = scope.get('reference_model')
    if scope.get('vote_episode'):
        budget = value if status == 'budget' else None
        vote = value['vote'] if budget is not None else value
        try:
            report, labels, amount = compare_episodes(doc, vote, baseline(vote, preferred), budget)
        except ValueError as exc:
            return str(exc)
        return f'{vote["plan"]} · 같은 예산 {amount:,}원\n\n' + summarize_episodes(report, labels)
    if status == 'budget':
        return vote_budget.summarize(value, baseline(value['vote'], preferred))
    stats = value['stats']
    compared = value['baselines'][baseline(value, preferred)]
    single = compared['stats']
    return (f'{value["plan"]}에서 {RESPONSE_RULES[value["rule"]]} 기준으로 예보 {len(value["models"])}개 중 '
            f'{value["required"]}개 이상이 동의할 때, 고농도일 {stats["events_served"]}일과 평상시 {stats["non_events_served"]}일에 '
            f'대응하고 {stats["spent_krw"]:,}원을 집행하는 것으로 계산했습니다. '
            f'{compared["label"]}만 사용하면 각각 {single["events_served"]}일과 {single["non_events_served"]}일, '
            f'{single["spent_krw"]:,}원입니다.')
