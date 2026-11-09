"""Read a budget target without turning it into a change of scenario inputs."""
import re

from clicomap.planning.forecast_budget_review import compare_top_up, review
from clicomap.planning.forecast_funding_schedule import SHARED_ACCOUNT, planned_accounts


CONFIRM_LAST = '앞선 지급은 그대로 두고 마지막 지급액만 조정'
CONFIRM_SHARED = '전용 재원은 유지하고 공통 예산만 조정'
BACK = '기존 대응 일정과 비용으로 돌아가기'
COMPARE_TOP_UP = '공통 보충 허용과 제한을 비교해줘'
KEEP_TOP_UP = '기존 공통 보충 규칙으로 최소 예산 보기'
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


def requested_budget(text, previous):
    inherited = previous or {}
    if re.fullmatch(_COMPARE_TOP_UP, text.strip()):
        return dict(budget_goal=True, target=inherited.get('target'), max_ordinary=inherited.get('max_ordinary'),
                    all_methods=bool(inherited.get('all_methods')), models=inherited.get('models', []),
                    rule=inherited.get('rule'), confirm_funding=bool(inherited.get('confirm_funding')), compare_top_up=True)
    if text == KEEP_TOP_UP and inherited.get('compare_top_up'):
        return {**inherited, 'compare_top_up': False}
    if inherited.get('budget_goal'):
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
            return {**inherited, **edit}
    pattern = rf'(?:(?:그럼|그러면)\s*)?(?P<scope>(?:(?:{_HERE}|{_ALL})\s*)*){_EVENT}(?:에|에\s*대해|은|이)?\s*{_TARGET}(?:{_ORDINARY})?\s*{_TAIL}\s*[, ]*{_QUESTION}[?!.]?'
    match = re.fullmatch(pattern, text.strip())
    if not match or not (match['minimum'] or match['at_least']):
        return None
    if match['ordinary'] is not None and not (match['maximum'] or match['at_most']):
        return None
    all_methods = bool(re.search(_ALL, match['scope']))
    return dict(budget_goal=True, target=int(match['target']), max_ordinary=int(match['ordinary']) if match['ordinary'] is not None else None,
                all_methods=all_methods, models=[] if all_methods else inherited.get('models', []), rule=inherited.get('rule'),
                confirm_last=bool(inherited.get('confirm_last')), confirm_funding=bool(inherited.get('confirm_funding')),
                compare_top_up=bool(inherited.get('compare_top_up')))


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

    selected = select_methods(replay, scope)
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
    if scope['all_methods'] and 'models' in request:
        return 'methods', '현재 일부 예보를 선택했습니다. 같은 조건을 연결된 예보 모두로 계산할까요?'
    rule = rule or scope.get('rule') or (request['rules'][0] if len(request['rules']) == 1 else None)
    if rule is None:
        return 'rule', '결과에서 비교에 사용할 경보 기준 하나를 골라주세요.'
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
