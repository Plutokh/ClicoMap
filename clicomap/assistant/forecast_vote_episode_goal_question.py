"""Read episode-specific budget goals and keep the saved funding choices explicit."""
import re

from clicomap.reporting.forecast_episode_response import MEASURES
from clicomap.reporting.forecast_vote_budget import budget_domain
from clicomap.reporting.forecast_vote_episode import minimum

from .forecast_policy_budget_question import CONFIRM_LAST, CONFIRM_SHARED


OPEN = '고농도 흐름 목표의 최소 예산 비교'
BACK = '고농도 흐름 최소 예산 닫기'
_PHRASES = {
    'first': r'첫\s*날|시작\s*일|시작한\s*날',
    'within_two': r'(?:이틀|2\s*일)\s*(?:안|이내)',
    'continued': r'지속(?:\s*일|된\s*날)?|이어진\s*날|이어지는\s*날',
}
_NUMBER = r'(?<!\d)([0-9]{1,3})\s*(?:회|건|번|일)(?!\d)'
_ORDINARY = re.compile(r'(?:평상시|기준\s*밖)\s*(?:대응(?:은|이|을)?\s*)?'
                       r'(?:(?:최대\s*([0-9]{1,3})\s*일)|(?:([0-9]{1,3})\s*일\s*(?:이하|이내|까지))|'
                       r'(?P<unlimited>제한\s*없(?:이|음)))')


def requested(text, previous, budget, *, opening=False):
    query = text.strip().rstrip('.!?')
    old = previous or {}
    settings = budget or {}
    if old and query in (CONFIRM_LAST, CONFIRM_SHARED):
        return dict(old, **{'confirm_funding' if query == CONFIRM_SHARED else 'confirm_last': True})
    found = [measure for measure, pattern in _PHRASES.items() if re.search(pattern, query)]
    measure_reply = len(found) == 1 and re.fullmatch(
        rf'(?:{_PHRASES[found[0]]})(?:\s*대응)?(?:\s*{_NUMBER}\s*(?:이상)?)?\s*(?:으로|로|이요|요)?', query)
    count_reply = re.fullmatch(_NUMBER+r'\s*(?:이상)?\s*(?P<change>으로|로|이요|요)?', query)
    if not opening and (not old or not (measure_reply or _ORDINARY.fullmatch(query)
                                        or count_reply and (not old.get('target') or count_reply['change'] in ('으로', '로')))):
        return None
    goal = dict(old or {key: settings[key] for key in ('confirm_last', 'confirm_funding', 'max_ordinary') if key in settings})
    if found or opening:
        goal['measure'] = found[0] if len(found) == 1 else None
    ordinary = _ORDINARY.search(query)
    high = _ORDINARY.sub('', query) if ordinary else re.split(r'평상시|기준\s*밖', query, maxsplit=1)[0]
    target_text = re.sub(_PHRASES['within_two'], '', high)
    targets = re.findall(_NUMBER, target_text)
    if targets or opening:
        opposite = re.search(r'최대\s*'+_NUMBER+'|'+_NUMBER+r'\s*(?:이하|이내|미만)', target_text)
        goal['target'] = int(targets[0]) if len(targets) == 1 and not opposite else None
    if opening or re.search(r'평상시|기준\s*밖', query):
        goal['ordinary_unclear'] = bool(re.search(r'평상시|기준\s*밖', query) and not ordinary)
    if ordinary:
        goal['max_ordinary'] = None if ordinary['unlimited'] else int(ordinary[1] or ordinary[2])
    return goal


def resolve(doc, vote, reference, goal):
    measure, target = goal.get('measure'), goal.get('target')
    if measure is None:
        return 'prompt', '어떤 대응 목표로 최소 예산을 계산할까요?', tuple(MEASURES.values())
    if target is None or target <= 0:
        return 'prompt', f'{MEASURES[measure]} 목표를 몇 회로 할까요? 예를 들어 “3회”라고 적어 주세요.', ()
    if goal.get('ordinary_unclear'):
        return 'prompt', '평상시 대응 상한을 알려주세요. “평상시 12일 이하” 또는 “평상시 제한 없이”라고 적을 수 있습니다.', ()
    request = vote['budget_request']
    lower, cap, final = budget_domain(request)
    if lower < cap and request.get('funding') and not goal.get('confirm_funding'):
        prompt = ('전용 재원과 앞선 공통 지급액을 유지하고 마지막 공통 지급액만 조정할까요?' if final else
                  '전용 재원과 공통 보충 규칙을 유지하고 공통 예산만 조정할까요?')
        return 'prompt', prompt, (CONFIRM_SHARED,)
    if lower < cap and final and not request.get('funding') and not goal.get('confirm_last'):
        return 'prompt', '앞선 지급액과 모든 지급일을 유지하고 마지막 지급액만 조정할까요?', (CONFIRM_LAST,)
    try:
        value = minimum(doc, vote, reference, measure, target, goal.get('max_ordinary'))
    except ValueError as exc:
        return 'prompt', str(exc), ()
    return 'episode_goal', dict(vote=vote, minimum=value), ()


def summarize(result):
    report = result['minimum']
    name = MEASURES[report['measure']]
    limit = report['max_ordinary']
    unit = '일' if report['measure'] == 'continued' else '건'
    heading = f'관측 {report["observed"]}{unit} 중 {name} {report["target"]}회 이상'
    if limit is not None:
        heading += f', 평상시 대응 {limit}일 이하'
    lines = []
    for case in report['cases'].values():
        if case['intervals']:
            amount, _ = case['intervals'][0]
            text = f'최소 {amount:,}원'
        elif case['best'] is not None:
            _, outcome = case['best']
            text = f'검토 범위에서 목표 미달 · 최대 {outcome.episodes}회'
        else:
            text = '검토 범위에서 평상시 대응 조건을 충족하는 금액 없음'
        lines.append(f'- {case["label"]} · {text}')
    return heading + '\n\n' + '\n'.join(lines) + '\n\n' + common_summary(report)


def common_summary(report):
    common = report['common_intervals']
    if common:
        return f'두 방식 모두 목표를 충족하는 최소 예산은 {common[0][0]:,}원입니다.'
    return '검토 범위에서 두 방식이 모두 목표를 충족하는 공통 예산은 없습니다.'
