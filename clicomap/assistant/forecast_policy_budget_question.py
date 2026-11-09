"""Read a budget target without turning it into a change of scenario inputs."""
import re

from clicomap.planning.forecast_budget_review import review


CONFIRM_LAST = '앞선 지급은 그대로 두고 마지막 지급액만 조정'
BACK = '기존 대응 일정과 비용으로 돌아가기'
_ALL = r'(?:연결된\s*예보\s*모두에서|모든\s*예보에서)'
_HERE = r'(?:지금\s*조건에서|현재\s*(?:예산(?:\s*상한)?(?:\s*(?:안|범위))?에서|조건에서)|예산\s*상한\s*안에서)'
_EVENT = r'(?:고농도\s*일|(?:관측\s*)?기준\s*(?:해당\s*)?일)'
_DAY_TARGET = r'(?P<minimum>최소\s*)?(?P<target>[0-9]{1,3})\s*일\s*(?P<at_least>이상\s*)?'
_TARGET = _DAY_TARGET + r'(?:에\s*)?대응'
_ORDINARY = (r'(?:하고|하면서|하되|[,.])\s*(?:평상시|기준\s*밖)\s*대응(?:은|을|이)?\s*'
             r'(?P<maximum>최대\s*)?(?P<ordinary>[0-9]{1,3})\s*일\s*(?P<at_most>이하|이내)?')
_QUESTION = r'최소\s*(?:총\s*)?예산(?:은|이|을)?\s*(?:얼마(?:야|예요|인가요|인지\s*알려\s*줘)?|알려\s*줘|찾아\s*줘|계산해\s*줘|구해\s*줘)(?:요)?'
_TAIL = r'(?:하려면|하면|하자면|이라면|라면|면|인\s*경우|일\s*때|로|를\s*위한)?'


def requested_budget(text, previous):
    inherited = previous or {}
    if inherited.get('budget_goal'):
        if text == CONFIRM_LAST:
            return {**inherited, 'confirm_last': True}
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
                confirm_last=bool(inherited.get('confirm_last')))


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
    if 'funding' in request:
        return 'funding', '전용 재원이 있는 시행안은 예산별 공통·전용 배분이 필요합니다. 이 비교는 공통 재원으로 계산할 수 있습니다.'
    if request.get('releases') and not scope.get('confirm_last'):
        return 'payment', '지급 날짜와 앞선 지급액을 유지하고, 마지막 지급액만 바꿔서 최소 예산을 찾을까요?'
    if scope['all_methods'] and 'models' in request:
        return 'methods', '현재 일부 예보를 선택했습니다. 같은 조건을 연결된 예보 모두로 계산할까요?'
    rule = rule or scope.get('rule') or (request['rules'][0] if len(request['rules']) == 1 else None)
    if rule is None:
        return 'rule', '결과에서 비교에 사용할 경보 기준 하나를 골라주세요.'
    return 'result', review(selected, rule, scope['target'], scope['max_ordinary'])


def summarize(replay, scope):
    try:
        status, value = resolve(replay, scope)
    except ValueError as exc:
        return str(exc)
    if status != 'result':
        return value
    first = value['rows'][0]
    cap = value['upper']
    count = len(value['methods'])
    if first['first_budget'] is None:
        return f'선택한 예보 {count}개에서 모두 목표를 충족한 시행안은 {cap:,}원 이하 구간에 없었습니다. 시행안별 최대 예산의 대응 결과를 확인할 수 있습니다.'
    least = first['first_budget']
    labels = ', '.join(row['plan'] for row in value['rows'] if row['first_budget'] == least)
    return (f'선택한 예보 {count}개에서 모두 목표를 충족하는 최소 총예산은 {least:,}원입니다. '
            f'{labels}을 적용했을 때의 가정 집행액과 목표를 충족하는 예산 구간을 결과에 표시했습니다.')
