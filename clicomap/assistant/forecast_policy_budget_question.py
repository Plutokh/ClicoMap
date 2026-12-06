"""Read a budget target without turning it into a change of scenario inputs."""
import re

from clicomap.planning.forecast_budget_review import compare_forecasts, compare_rules, compare_top_up, forecast_scope_example, forecast_budget_limits, forecast_budget_plan, forecast_scope_rows, forecast_set_rows, forecast_sets_at_budget, review, tradeoff_option
from clicomap.planning.forecast_decision import RESPONSE_RULES
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT, planned_accounts

from .forecast_replay_rule_question import CONFIRM, budget_scope, budget_scopes, single_budget_rule


CONFIRM_LAST = '앞선 지급은 그대로 두고 마지막 지급액만 조정'
CONFIRM_SHARED = '전용 재원은 유지하고 공통 예산만 조정'
BACK = '기존 대응 일정과 비용으로 돌아가기'
COMPARE_TOP_UP = '공통 보충 허용과 제한을 비교해줘'
KEEP_TOP_UP = '기존 공통 보충 규칙으로 최소 예산 보기'
COMPARE_RULE_BUDGETS = '두 경보 기준의 최소 예산도 비교해줘'
_ALL = r'(?:연결된\s*예보\s*모두에서|모든\s*예보에서)'
_HERE = r'(?:지금\s*조건에서|현재\s*(?:예산(?:\s*상한)?(?:\s*(?:안|범위))?에서|조건에서)|예산\s*상한\s*안에서)'
_EVENT = r'(?:고농도\s*일|(?:관측\s*)?기준\s*(?:해당\s*)?일)'
_DAY_TARGET = r'(?P<minimum>최소\s*)?(?P<target>[0-9]{1,3})\s*일\s*(?P<at_least>이상\s*)?'
_TARGET = _DAY_TARGET + r'(?:에\s*)?대응'
_ORDINARY = (r'(?:하고|하면서|하되|[,.])\s*(?:평상시|기준\s*밖)\s*대응(?:은|을|이)?\s*'
             r'(?P<maximum>최대\s*)?(?P<ordinary>[0-9]{1,3})\s*일\s*(?P<at_most>이하|이내)?')
_QUESTION = r'최소\s*(?:총\s*)?예산(?:은|이|을)?\s*(?:얼마(?:야|예요|인가요|인지\s*알려\s*줘)?|알려\s*줘|찾아\s*줘|계산해\s*줘|구해\s*줘)(?:요)?'
_TAIL = r'(?:하려면|하면|하자면|이라면|라면|면|인\s*경우|일\s*때|로|를\s*위한)?'
_COMPARE_TOP_UP = (
    r'(?:(?:그럼|그러면)\s*)?공통\s*(?:예산\s*)?보충(?:을|은)?\s*'
    r'(?:허용\s*(?:과|및|이랑|하고)\s*제한(?:을|은)?|허용할\s*때(?:와|랑)\s*(?:제한|금지)할\s*때)\s*'
    r'(?:(?:의\s*)?최소\s*예산(?:과\s*대응일)?(?:을|를)?\s*)?(?:비교|대조)해\s*줘(?:요)?[?!.]?'
)
_EXPLAIN = {
    'why': r'(?:왜\s*(?:두\s*(?:경보\s*)?기준에서\s*)?(?:공통으로\s*)?(?:가능한\s*)?예산이\s*없(?:어|나요|는지\s*알려\s*줘)|어떤\s*조건\s*때문에\s*두\s*(?:경보\s*)?기준에서\s*(?:동시에\s*)?목표를\s*못\s*맞춰)',
    'high': r'(?:평상시|기준\s*밖)\s*(?:대응\s*)?상한을\s*유지하면\s*고농도\s*일에\s*최대\s*며칠\s*대응할\s*수\s*있(?:어|나요)',
    'ordinary': r'고농도\s*일\s*(?:대응\s*)?목표를\s*유지하려면\s*(?:평상시|기준\s*밖)\s*대응을\s*며칠까지\s*허용해야\s*해(?:요)?',
}


_FORECAST_VIEWS = ('forecast_sets', 'same_budget')


_GOAL = re.compile(rf'(?:(?:그럼|그러면)\s*)?(?P<scope>(?:(?:{_HERE}|{_ALL})\s*)*){_EVENT}(?:에|에\s*대해|은|이)?\s*{_TARGET}(?:{_ORDINARY})?\s*{_TAIL}\s*[, ]*{_QUESTION}')


def requested_budget(text, previous):
    inherited = previous or {}
    rules = inherited.get('rules', []) if inherited.get('rule_comparison') else inherited.get('budget_rules', [])
    if len(rules) == 2 and re.fullmatch(r'(?:(?:그럼|그러면)\s*)?(?:두\s*(?:경보\s*)?기준(?:의|별)?\s*)?최소\s*예산도\s*(?:(?:비교|계산)해|알려)\s*줘(?:요)?[?!.]?', text.strip()):
        return dict(budget_goal=True, target=inherited.get('target'), max_ordinary=inherited.get('max_ordinary'),
                    all_methods=bool(inherited.get('all_methods')), models=inherited.get('models', []), budget_rules=rules,
                    confirm_last=bool(inherited.get('confirm_last')), confirm_funding=bool(inherited.get('confirm_funding')))
    if re.fullmatch(_COMPARE_TOP_UP, text.strip()):
        return dict(budget_goal=True, target=inherited.get('target'), max_ordinary=inherited.get('max_ordinary'),
                    all_methods=bool(inherited.get('all_methods')), models=inherited.get('models', []),
                    rule=inherited.get('rule'), confirm_funding=bool(inherited.get('confirm_funding')), compare_top_up=True)
    if text == KEEP_TOP_UP and inherited.get('compare_top_up'):
        return {**inherited, 'compare_top_up': False}
    if inherited.get('forecast_sets'):
        if not rules:
            selected_rule, _ = single_budget_rule(text)
            if selected_rule:
                return {**inherited, 'rule': selected_rule}
        if inherited.get('same_budget') and inherited.get('budget_focus') == 'same_budget':
            if detail := _same_budget_detail(text):
                return {**inherited, 'same_budget_detail': detail}
        pending = inherited.get('same_budget', {}).get('reference') == 'choose'
        check = _same_budget_request(text, allow_reply=pending)
        if check is not None:
            scope = {**inherited, 'budget_focus': 'same_budget', 'same_budget': check}
            if not pending:
                scope.pop('same_budget_detail', None)
            return scope
    if '조합' in text and '비교' in text:
        explicit_rule, groups_text = single_budget_rule(text, prefix=True)
        sets = _forecast_sets(groups_text)
        if sets is not None and ('예보' in groups_text or any(sets['forecast_sets'])):
            scope = {key: value for key, value in inherited.items() if key not in ('same_budget', 'same_budget_detail')} if inherited.get('budget_goal') else {
                'budget_goal': True, 'target': inherited.get('target'), 'max_ordinary': inherited.get('max_ordinary'),
                'all_methods': False, 'models': [], 'rule': inherited.get('rule'),
                'confirm_last': bool(inherited.get('confirm_last')), 'confirm_funding': bool(inherited.get('confirm_funding')),
                'compare_top_up': False, 'budget_rules': rules,
            }
            if scope.get('compare_top_up'):
                scope['compare_top_up'] = False
            if explicit_rule:
                scope.update(rule=explicit_rule, budget_rules=[])
            return {**scope, 'budget_focus': 'forecast_sets', **sets}
    if inherited.get('budget_goal'):
        if rules and inherited.get('target') is not None:
            forecast_scope = _forecast_scope(text)
            if forecast_scope is not None:
                return {**inherited, 'budget_focus': 'forecast_scope', 'omitted_forecast': forecast_scope or None}
            for focus, pattern in _EXPLAIN.items():
                if re.fullmatch(rf'(?:(?:그럼|그러면)\s*)?{pattern}[?!.]?', text.strip()):
                    return {**inherited, 'budget_focus': focus}
        if text == CONFIRM_LAST:
            return {**inherited, 'confirm_last': True}
        if text == CONFIRM_SHARED:
            return {**inherited, 'confirm_funding': True}
        if inherited.get('target') is None:
            answer = _target_reply(text)
            if answer:
                return {**inherited, **answer}
        edit = _goal_edit(text)
        if edit:
            updated = {**inherited, **edit}
            if inherited.get('budget_focus') and inherited['budget_focus'] not in _FORECAST_VIEWS:
                updated['budget_focus'] = None
            return updated
    named_rules, goal_text = budget_scope(text)
    match = _GOAL.fullmatch(goal_text.strip().rstrip('?!.').rstrip())
    if not match or not (match['minimum'] or match['at_least']):
        return None
    if match['ordinary'] is not None and not (match['maximum'] or match['at_most']):
        return None
    all_methods = bool(re.search(_ALL, match['scope']))
    rules = named_rules or rules
    goal = dict(budget_goal=True, target=int(match['target']), max_ordinary=int(match['ordinary']) if match['ordinary'] is not None else None,
                all_methods=all_methods, models=[] if all_methods else inherited.get('models', []), rule=inherited.get('rule'),
                confirm_last=bool(inherited.get('confirm_last')), confirm_funding=bool(inherited.get('confirm_funding')),
                compare_top_up=bool(inherited.get('compare_top_up')) and not rules, budget_rules=rules)
    return {**inherited, **goal} if inherited.get('forecast_sets') and inherited.get('target') is None else goal


def split_combined_budget(text, previous=None):
    """Keep operating text separate from explicitly named alert-budget goals."""
    if '예산' not in text:
        return None, text, []
    unquoted = re.sub(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’', lambda item: ' '*len(item[0]), text)
    goals = []
    for start, end in budget_scopes(unquoted):
        match = _GOAL.match(unquoted, end)
        if not match:
            continue
        suffix = text[match.end():].lstrip(' \t\r')
        if suffix and suffix[0] not in ',，.!?。！？;；\n':
            continue
        phrase = text[start:match.end()].strip()
        goal = requested_budget(phrase, previous)
        if goal:
            goals.append((start, match.end(), phrase, goal))
    if not goals:
        return None, text, []
    pieces = []
    cursor = 0
    for start, end, _, _ in goals:
        pieces.append(text[cursor:start].strip(' \t\r\n,，.!?。！？;；'))
        cursor = end
    pieces.append(text[cursor:].strip(' \t\r\n,，.!?。！？;；'))
    operating = '\n'.join(piece for piece in pieces if piece)
    if not operating and len(goals) == 1:
        return None, text, []
    first = goals[0][3]
    if any(goal != first for _, _, _, goal in goals[1:]):
        return None, operating, list(dict.fromkeys(phrase for _, _, phrase, _ in goals))
    return first, operating, []


def _same_budget_detail(text):
    group = r'(?P<{name}>[AB])(?:안|\s*조합)?(?:이|가|은|는|을)?\s*'
    failure = (r'(?:목표를?\s*)?(?:안\s*(?:됐|되|돼)|실패했|못\s*맞(?:췄|춰)|'
               r'못\s*했|미달했|떨어졌|충족하지\s*못했|부족했|부족해)(?:어|나요|어요|는지\s*알려\s*줘)?')
    why = re.fullmatch(
        rf'(?:(?:그럼|그러면)\s*)?(?:왜\s*(?:{group.format(name="after")})?|{group.format(name="before")}왜\s*){failure}[?!.]?',
        text.strip(), re.I)
    if why:
        return (why['after'] or why['before'] or 'all').upper()
    evidence = re.fullmatch(
        rf'(?:(?:{group.format(name="selected")})\s*)?(?:예보별\s*(?:판정|결과)|(?:판정|미충족|차이)\s*근거)(?:를|을)?'
        r'\s*(?:보여\s*줘|알려\s*줘|확인해\s*줘)[?!.]?', text.strip(), re.I)
    return (evidence['selected'] or 'all').upper() if evidence else None


def _same_budget_request(text, *, allow_reply=False):
    from decimal import Decimal

    from .extraction_grounding import MONEY_NUM, number_value

    prefix = r'(?:(?:그럼|그러면)\s*)?'
    destination = r'(?:(?:[AB](?:안|\s*조합)?(?:에(?:도)?|도|은|는)|두\s*조합(?:에(?:도)?|도|이\s*다|이|을|\s*다)?|둘\s*다)\s*)?'
    question = (r'(?:목표를\s*충족(?:해|하나요|할\s*수\s*있어)|가능(?:해|한가요|한지\s*확인해\s*줘)'
                r'|돼|될까|보면|확인해\s*줘|비교해\s*줘|적용해\s*줘|며칠\s*대응해)(?:요)?[?!.]?')
    query = text.strip()
    group = re.fullmatch(rf'{prefix}([AB])(?:안|\s*조합)?(?:의)?\s*(?:최소\s*)?예산\s*(?:으로|이면|에서도)\s*{destination}{question}', query, re.I)
    if group:
        return {'reference': group[1].upper()}
    reverse = re.fullmatch(rf'{prefix}([AB])(?:안|\s*조합)?(?:의)?\s*최소\s*예산을\s*[AB](?:안|\s*조합)?(?:에도|에)\s*적용하면[?!.]?', query, re.I)
    if reverse:
        return {'reference': reverse[1].upper()}
    same = re.fullmatch(rf'{prefix}(?:두\s*조합에\s*)?(?P<current>현재\s*예산(?:\s*한도)?|같은\s*예산)(?:로|으로|을|를)?\s*{destination}{question}', query, re.I)
    if same:
        return {'reference': 'cap' if same['current'].startswith('현재') else 'choose'}
    if allow_reply:
        reply = re.fullmatch(r'([AB])(?:안|\s*조합)?(?:의)?\s*최소\s*예산(?:으로)?[.!]?', query, re.I)
        if reply:
            return {'reference': reply[1].upper()}
        if re.fullmatch(r'현재\s*예산(?:\s*한도)?(?:로|으로)?[.!]?', query):
            return {'reference': 'cap'}
    tail = rf'(?:이면|으로|에서)\s*{destination}{question}'
    if allow_reply:
        tail = rf'(?:{tail}|(?:으로|로)?[.!]?)'
    money = re.fullmatch(rf'{prefix}(?:예산\s*)?(?P<amount>{MONEY_NUM})\s*(?P<unit>원|억)\s*{tail}', query, re.I)
    if money:
        try:
            amount = Decimal(str(number_value(money['amount'])))
        except (ValueError, OverflowError):
            return {'invalid': True}
        if money['unit'] == '억':
            amount *= 100_000_000
        if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
            return {'invalid': True}
        return {'amount': int(amount)}
    return None


def _forecast_sets(text):
    from .forecast_policy_replay import MODEL_TEXT

    prefix = r'(?:(?:그럼|그러면)\s*)?'
    end = r'(?:의\s*)?(?:최소\s*예산(?:을|를)?\s*)?비교(?:해\s*줘|해\s*주세요|해\s*볼래)?(?:요)?[?!.]?'
    patterns = (
        rf'{prefix}(?:예보\s*)?조합\s*A(?:안)?\s*(?:는|은|[:：])\s*(?P<left>.+?)\s*[,，;]\s*'
        rf'(?:조합\s*)?B(?:안)?\s*(?:는|은|[:：])\s*(?P<right>.+?)\s*(?:로|으로)?\s*{end}',
        rf'{prefix}(?P<left>.+?)\s*(?:예보\s*)?조합\s*(?:과|와|대비|vs[.]?)\s*'
        rf'(?P<right>.+?)\s*(?:예보\s*)?조합(?:을|를)?\s*{end}',
    )
    query = text.strip()
    match = next((result for pattern in patterns if (result := re.fullmatch(pattern, query, re.I))), None)
    if not match:
        return None
    groups = []
    unknown = []
    for side in ('left', 'right'):
        models = []
        for name in re.split(r'\s*(?:[·,+/]|과|와|이랑|랑|및|그리고)\s*', match[side]):
            name = name.strip()
            found = [model for model, pattern in MODEL_TEXT.items()
                     if re.fullmatch(rf'(?:{pattern})(?:\s*(?:예보|모델|모형))?', name, re.I)]
            if len(found) == 1:
                models.append(found[0])
            else:
                unknown.append(name or '빈 이름')
        groups.append(list(dict.fromkeys(models)))
    return dict(forecast_sets=groups, unknown_forecasts=list(dict.fromkeys(unknown)))


def forecast_sets_error(scope):
    unknown = scope.get('unknown_forecasts')
    if unknown:
        names = ', '.join(unknown)
        return f'예보 이름을 확인할 수 없습니다. “{names}”의 정확한 이름을 알려주세요.'
    return None


def _forecast_scope(text):
    from .forecast_policy_replay import MODEL_TEXT

    prefix = r'(?:(?:그럼|그러면)\s*)?'
    question = r'(?:(?:공통\s*)?최소\s*예산(?:은|이)?\s*)?(?:어떻게\s*달라(?:져|지나요)?|얼마(?:야|인가요)|비교해\s*줘)(?:요)?[?!.]?'
    query = text.strip()
    if re.fullmatch(rf'{prefix}예보(?:를|는)?\s*하나씩\s*(?:빼면|제외하면)\s*{question}', query):
        return ''
    for model, pattern in MODEL_TEXT.items():
        if re.fullmatch(rf'{prefix}(?:{pattern})(?:을|를|은|는)?\s*(?:빼면|제외하면)\s*{question}', query, re.I):
            return model
    return None


def _target_reply(text):
    high = rf'(?:{_EVENT}(?:에|은|이)?\s*)?{_DAY_TARGET}(?:에?\s*대응(?:하고|하되)?)?'
    ordinary = (r'(?:(?:[,，]|그리고)?\s*(?:평상시|기준\s*밖)\s*(?:대응(?:은|을|이)?\s*)?'
                r'(?P<maximum>최대\s*)?(?P<ordinary>[0-9]{1,3})\s*일\s*(?P<at_most>이하|이내)?)?')
    match = re.fullmatch(rf'{high}\s*{ordinary}\s*(?:으로|로|이요|입니다)?[.!]?', text.strip())
    if not match or (match['ordinary'] is not None and not (match['maximum'] or match['at_most'])):
        return None
    return {'target': int(match['target']),
            'max_ordinary': int(match['ordinary']) if match['ordinary'] is not None else None}


def _goal_edit(text):
    prefix = r'(?:(?:그럼|그러면)\s*)?'
    tail = r'(?:\s*(?:로|으로)?\s*(?:바꿔\s*줘|다시\s*계산해\s*줘)(?:요)?)?[?!.]?'
    target = re.fullmatch(rf'{prefix}{_EVENT}(?:에|은|이)?\s*(?:대응(?:은|을|이)?\s*)?{_DAY_TARGET}{tail}', text)
    if target and (target['minimum'] or target['at_least']):
        return {'target': int(target['target'])}
    ordinary = re.fullmatch(rf'{prefix}(?:평상시|기준\s*밖)\s*대응(?:은|을|이)?\s*(?:최대\s*)?([0-9]{{1,3}})\s*일\s*(?:이하|이내){tail}', text)
    if ordinary:
        return {'max_ordinary': int(ordinary[1])}
    if re.fullmatch(rf'{prefix}(?:평상시|기준\s*밖)\s*대응\s*(?:제한|상한)(?:은|을)?\s*(?:빼\s*줘|없애\s*줘)(?:요)?[?!.]?', text):
        return {'max_ordinary': None}
    return None


def looks_like_budget_target(text):
    return bool(re.search(r'최소\s*(?:총\s*)?예산|얼마부터\s*가능', text) and re.search(_EVENT, text) and '대응' in text)


def resolve(replay, scope, rule=None):
    from .forecast_policy_choice_question import select_methods

    named = scope.get('budget_focus') in _FORECAST_VIEWS
    selected = replay if named else select_methods(replay, scope)
    request = selected['request']
    comparing = scope.get('compare_top_up')
    if comparing and not request.get('funding'):
        return 'needs_funding', '조치별 전용액을 먼저 정해 주세요. 그 금액을 유지한 상태에서 공통 보충 두 조건을 비교할 수 있습니다.'
    if scope['target'] is None:
        return 'target', ('고농도일에 최소 며칠 대응하는 것이 목표인가요? 평상시 대응 상한도 정했다면 함께 알려주세요. '
                          '예를 들어 “고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?”라고 물을 수 있습니다.')
    if 'funding' in request:
        if planned_accounts(request)[SHARED_ACCOUNT] and not scope.get('confirm_funding'):
            prompt = '전용액과 공통 보충 규칙을 유지하고 공통 예산만 조정할까요?'
            if request.get('releases'):
                prompt = '전용 재원의 지급액·지급일과 공통 보충 규칙은 유지하고, 마지막 공통 지급액만 조정할까요?'
            if comparing:
                prompt = ('전용 재원 지급과 앞선 공통 지급을 고정하고, 마지막 공통 지급액만 조정해 두 규칙을 비교할까요?'
                          if request.get('releases') else '전용액을 고정하고 공통 예산만 조정해 두 규칙을 비교할까요?')
            return 'funding', prompt
    elif request.get('releases') and not scope.get('confirm_last'):
        return 'payment', '지급 날짜와 앞선 지급액을 유지하고, 마지막 지급액만 바꿔서 최소 예산을 찾을까요?'
    if not named and scope['all_methods'] and 'models' in request:
        return 'methods', '현재 일부 예보를 선택했습니다. 같은 조건을 연결된 예보 모두로 계산할까요?'
    pair = scope.get('budget_rules')
    if pair:
        if not set(pair) <= set(request['rules']):
            return 'alert_rules', CONFIRM
        return 'rule_budgets', compare_rules(selected, pair, scope['target'], scope['max_ordinary'],
                                             keep_forecast_profiles=bool(scope.get('forecast_sets')))
    rule = rule or scope.get('rule') or (request['rules'][0] if len(request['rules']) == 1 else None)
    if named and rule not in request['rules']:
        if rule is None:
            return 'forecast_rule', '두 예보 조합을 어떤 경보 기준으로 비교할까요?'
        available = ' · '.join(RESPONSE_RULES[key] for key in request['rules'])
        return 'forecast_rule', f'저장된 결과에서 사용할 수 있는 경보 기준은 {available}입니다. 비교 기준을 선택해 주세요.'
    if rule is None:
        return 'rule', '결과에서 비교에 사용할 경보 기준 하나를 골라주세요.'
    if named:
        return 'forecast_budgets', compare_forecasts(selected, rule, scope['target'], scope['max_ordinary'])
    if comparing:
        return 'comparison', compare_top_up(selected, rule, scope['target'], scope['max_ordinary'])
    return 'result', review(selected, rule, scope['target'], scope['max_ordinary'])


def summarize(replay, scope):
    try:
        status, value = resolve(replay, scope)
    except ValueError as exc:
        return str(exc)
    if status == 'comparison':
        return _summarize_comparison(value)
    focus = scope.get('budget_focus')
    if status in ('forecast_budgets', 'rule_budgets') and focus in _FORECAST_VIEWS:
        return _explain_same_budget(value, scope) if focus == 'same_budget' else _explain_forecast_sets(value, scope)
    if status == 'rule_budgets':
        if focus == 'forecast_scope':
            return _explain_forecast_scope(value, scope.get('omitted_forecast'))
        if focus and (focus != 'why' or value['common'][0]['first_budget'] is None):
            return _explain(value, focus)
        minima = []
        for case in value['cases']:
            minimum = case['rows'][0]['first_budget']
            outcome = (f'{minimum:,}원부터 목표를 충족합니다.' if minimum is not None
                       else '현재 한도에서 목표를 충족한 시행안이 없었습니다.')
            minima.append(f'{RESPONSE_RULES[case["rule"]]} 기준에서는 {outcome}')
        both = value['common'][0]
        common = both['first_budget']
        shared = (f'{both["plan"]}에서 어느 기준을 써도 목표를 충족하는 최소 총예산은 {common:,}원입니다.' if common is not None
                  else '현재 한도에서 어느 기준을 써도 목표를 충족하는 같은 시행안·예산 조합은 없었습니다.')
        return ' '.join([*minima, shared])
    if status != 'result':
        return value
    first = value['rows'][0]
    cap = value['upper']
    count = len(value['methods'])
    if first['first_budget'] is None:
        return f'선택한 예보 {count}개에서 모두 목표를 충족한 시행안은 {cap:,}원 이하 구간에 없었습니다. 시행안별 최대 예산의 대응 결과를 확인할 수 있습니다.'
    least = first['first_budget']
    labels = ', '.join(row['plan'] for row in value['rows'] if row['first_budget'] == least)
    if value['reserved']:
        fixed = value['reserve_total']
        return (f'선택한 예보 {count}개에서 모두 목표를 충족하는 최소 총예산은 {least:,}원입니다. '
                f'전용액 {fixed:,}원과 공통 예산 {least - fixed:,}원으로 구성됩니다.')
    return (f'선택한 예보 {count}개에서 모두 목표를 충족하는 최소 총예산은 {least:,}원입니다. '
            f'{labels}을 적용했을 때의 가정 집행액과 목표를 충족하는 예산 구간을 결과에 표시했습니다.')


def _explain_same_budget(comparison, scope):
    if error := forecast_sets_error(scope):
        return error
    request = scope['same_budget']
    try:
        plan = forecast_budget_plan(comparison, scope.get('budget_plan'))
        if request.get('reference') == 'choose':
            cases = forecast_set_rows(plan, scope['forecast_sets'])
            choices = [f'{case["group"]}의 최소 예산' for case in cases if case['intervals']]
            choices.append('현재 예산 한도')
            return f'어느 금액으로 비교할까요? {" 또는 ".join(choices)}를 선택하거나 금액을 직접 알려주세요.'
        budget, rows = forecast_sets_at_budget(comparison, plan, scope['forecast_sets'], request)
    except ValueError as exc:
        return str(exc)
    if detail := scope.get('same_budget_detail'):
        return _explain_same_budget_evidence(comparison['cases'][0], plan, budget, rows, detail)
    replies = []
    for row in rows:
        name = row['group']
        if row['feasible']:
            replies.append(f'{name} 조합은 목표를 충족합니다.')
            continue
        reasons = list(dict.fromkeys(reason for item in row['records'] for reason in item['failures']))
        replies.append(f'{name} 조합은 {" · ".join(reasons)} 때문에 목표를 충족하지 못합니다.')
    rule = f'{RESPONSE_RULES[comparison["cases"][0]["rule"]]} 기준 · ' if len(comparison['cases']) == 1 else ''
    return f'{rule}{plan["plan"]} 시행안에 같은 예산 {budget:,}원을 적용했습니다. ' + ' '.join(replies)


def _explain_same_budget_evidence(base, plan, budget, groups, detail):
    selected = [group for group in groups if detail == 'ALL' or detail == group['group']]
    parts = [f'{plan["plan"]} 시행안에 같은 예산 {budget:,}원을 적용했습니다.']
    for group in selected:
        name = group['group']
        if group['feasible']:
            ordinary = f', 평상시 최대 {group["ordinary"]}일' if base['max_ordinary'] is not None else ''
            parts.append(f'{name} 조합은 고농도일 최소 {group["events"]}일{ordinary} 대응으로 목표를 충족했습니다.')
            continue
        for row in forecast_budget_limits(group, base['target'], base['max_ordinary']):
            deficits = []
            if row['events'] < base['target']:
                deficits.append(f'고농도일 {row["events"]}일 대응으로 목표 {base["target"]}일보다 {base["target"] - row["events"]}일 부족')
            if base['max_ordinary'] is not None and row['ordinary'] > base['max_ordinary']:
                deficits.append(f'평상시 {row["ordinary"]}일 대응으로 상한 {base["max_ordinary"]}일보다 {row["ordinary"] - base["max_ordinary"]}일 초과')
            label = row['label'].split('·', 1)[0].strip()
            parts.append(f'{name} 조합의 {label} ({RESPONSE_RULES[row["rule"]]} 기준)에서 {"했고, ".join(deficits)}했습니다.')
    return ' '.join(parts)


def _explain_forecast_sets(comparison, scope):
    if error := forecast_sets_error(scope):
        return error
    try:
        plan = forecast_budget_plan(comparison, scope.get('budget_plan'))
        rows = forecast_set_rows(plan, scope['forecast_sets'])
    except ValueError as exc:
        return str(exc)
    outcomes = []
    for row in rows:
        name = row['group']
        if row['intervals']:
            outcomes.append(f'{name} 조합의 최소 예산은 {row["intervals"][0][0]:,}원입니다.')
        else:
            outcomes.append(f'{name} 조합은 현재 한도 내에서 목표를 충족하는 예산이 없습니다.')
    rule = f'{RESPONSE_RULES[comparison["cases"][0]["rule"]]} 기준 · ' if len(comparison['cases']) == 1 else ''
    return f'{rule}{plan["plan"]} 시행안을 그대로 두고 비교했습니다. ' + ' '.join(outcomes)


def _explain_forecast_scope(comparison, omitted):
    rows = forecast_scope_rows(comparison['common'][0])
    if not rows:
        return '현재 계산에 예보가 하나 있습니다. 예보를 뺐을 때의 차이는 같은 조건에 예보를 두 개 이상 연결하면 볼 수 있습니다.'
    if omitted is not None and not any(row['omitted'] == omitted for row in rows):
        return '말씀하신 예보는 현재 계산에 포함되어 있지 않습니다. 결과에서 지금 비교 중인 예보를 확인할 수 있습니다.'
    plan, row = forecast_scope_example(comparison, omitted)
    if row is None:
        label = '해당 예보를 제외해도' if omitted else '예보를 하나씩 제외해도'
        return f'{label} 같은 시행안·예산으로 두 경보 기준의 목표를 충족한 경우가 없었습니다.'
    minimum = row['intervals'][0][0]
    before = plan['first_budget']
    label = row['label'].removesuffix('·연구 보정')
    if before is None:
        current = '현재 비교에선 이 시행안의 목표를 충족하지 못했습니다.'
    elif before == minimum:
        current = '이 시행안의 최소 예산은 현재 비교와 같습니다.'
    else:
        current = f'현재 예보를 모두 포함할 때는 같은 시행안에 최소 {before:,}원이 필요합니다.'
    return f'{label}를 제외하고 남은 예보에서 {plan["plan"]}의 최소 예산은 {minimum:,}원입니다. {current}'


def _explain(comparison, focus):
    first = comparison['cases'][0]
    candidates = comparison['common']
    if focus == 'why' and all(row['tradeoff']['different_budgets'] for row in candidates):
        return '각 예보와 경보 기준에서는 목표를 맞출 수 있지만, 같은 시행안에서 공통으로 가능한 예산 구간이 겹치지 않습니다.'
    if focus == 'ordinary':
        plan, option = tradeoff_option(comparison, 'high')
        if plan is None:
            return '평상시 대응 상한을 풀어도 현재 예산 한도 안에서 두 기준 모두에 고농도일 목표를 충족하는 시행안이 없습니다.'
        days, budget = option
        return f'고농도일 {first["target"]}일 대응 목표를 유지하려면 평상시 대응을 {days}일까지 허용해야 합니다. {plan["plan"]}에 {budget:,}원일 때 두 기준에서 가능합니다.'
    plan, option = tradeoff_option(comparison, 'ordinary')
    if plan is None:
        return '현재 예산 범위에서 두 기준 모두에 평상시 대응 상한을 지키는 시행안이 없습니다. 결과에서 기준·예보별 이유를 볼 수 있습니다.'
    days, budget = option
    condition = f'평상시 대응 {first["max_ordinary"]}일 상한을 유지하면' if first['max_ordinary'] is not None else '현재 예산 범위에서는'
    return f'{condition} 두 기준에서 모두 고농도일에 최대 {days}일 대응할 수 있습니다. {plan["plan"]}의 가정 예산은 {budget:,}원입니다.'


def _summarize_comparison(comparison):
    clauses = []
    for label, case in zip(('허용', '제한'), comparison['cases'], strict=True):
        row = case['rows'][0]
        minimum = row['first_budget']
        cost = f'최소 총예산 {minimum:,}원' if minimum is not None else '현재 한도에서 목표 미충족'
        counts = [item.events for item in row['by_method_at_cap'].values()]
        low, high = min(counts), max(counts)
        days = str(low) if low == high else f'{low}~{high}'
        clauses.append(f'{label} 시 {cost}, 같은 상한에서 고농도일 {days}일 대응')
    return '전용액과 지급 일정을 유지하고 공통 보충 규칙만 비교했습니다. ' + ' · '.join(clauses) + '입니다.'
