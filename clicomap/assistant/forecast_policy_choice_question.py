"""Resolve read-only requests for policy choices that hold across forecasts."""
import re

from clicomap.planning.forecast_decision import RESPONSE_RULES
from clicomap.planning.forecast_policy_choice import review


CONFIRM_METHODS = '연결된 예보 모두로 시행안 비교'
ROBUST = r'(?:예보|예측\s*방법|모델).{0,16}(?:바뀌어도|달라져도|관계없이|상관없이|모두에서|모두\s*적용)'
TARGET = r'(?:(?:최소\s*)(\d+)\s*일(?:\s*이상)?|(\d+)\s*일\s*이상)\s*(?:에\s*)?대응'


def requested_choice(text):
    if not re.search(ROBUST,text) or not re.search(r'시행안|운영안|조합|정책|대응',text):
        return None
    safe = re.sub(r'PM\s*2[.]5','PM',text,flags=re.I)
    matches = list(re.finditer(TARGET,safe))
    if len(matches)>1 or re.search(r'\d|다시\s*계산|바꿔\s*(?:줘|요|서)|새\s*질문|감축량|건강\s*편익',
                                  re.sub(TARGET,'',safe)):
        return None
    from .forecast_policy_replay import MODEL_TEXT, RULES
    rules = [key for key,pattern in RULES.items() if re.search(pattern,text)]
    models = [key for key,pattern in MODEL_TEXT.items() if re.search(pattern,text,re.I)]
    exclusions = any(re.match(r'\s*(?:은|는|을|를)?\s*(?:말고|빼고|제외)',text[match.end():])
        for pattern in (*MODEL_TEXT.values(),*RULES.values()) for match in re.finditer(pattern,text,re.I))
    minimum = int(matches[0][1] or matches[0][2]) if matches else None
    return dict(minimum=minimum,rule=rules[0] if len(rules)==1 else None,models=models,exclusions=exclusions)


def select_methods(replay, scope):
    if scope.get('exclusions'):
        raise ValueError('비교에 포함할 예보와 경보 기준을 긍정문으로 알려주세요.')
    models = scope.get('models',[])
    if not models:
        return replay
    available = {row['model'] for row in replay['scenarios']}
    if not set(models)<=available:
        raise ValueError('지정한 예보의 계산이 아직 없습니다.')
    return {**replay,'scenarios':[row for row in replay['scenarios'] if row['model'] in models]}


def summarize(replay, scope):
    rules = replay['request']['rules']
    rule = scope.get('rule') or (rules[0] if len(rules)==1 else None)
    if rule is None:
        return '어떤 경보 기준으로 시행안을 비교할까요? 결과에서 점예측이나 예측 상한처럼 기준 하나를 선택해 주세요.'
    try:
        selected = select_methods(replay,scope)
        result = review(selected,rule,scope.get('minimum'))
        if scope.get('rank_evidence'):
            from .forecast_policy_rank_question import rank_summary
            return rank_summary(selected, rule, result)
    except ValueError as exc:
        return str(exc)
    methods = len(result['methods'])
    start = f'{RESPONSE_RULES[rule]} 기준에서 같은 관측을 놓고 예보 {methods}개를 비교했습니다.'
    if result['minimum'] is None:
        common = result['common_best_response']
        if not common:
            return f'{start} 모든 예보에서 공통으로 가장 많이 대응한 안은 없습니다. 시행안별 대응일과 집행액 범위를 확인해 주세요.'
        labels = [row['label'] for row in result['records'] if row['id'] in common]
        return f'{start} 모든 예보에서 기준 해당일에 가장 많이 대응한 안은 {", ".join(labels)}입니다. 공동 최다인 경우도 포함합니다.'
    if not result['leaders']:
        return f'{start} 기준일 {result["minimum"]}일 이상에 대응한 안이 모든 예보에서 공통으로 나오지는 않았습니다.'
    labels = [row['label'] for row in result['records'] if row['id'] in result['leaders']]
    return (f'{start} {result["eligible_count"]}개 안이 모든 예보에서 기준일 {result["minimum"]}일 이상에 대응했습니다. '
            f'예보별 집행액 중 가장 큰 값이 최소인 안은 {", ".join(labels)}이며 {result["lowest_max_spending"]:,}원입니다.')
