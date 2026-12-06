"""Recognize follow-up questions about the reasons a policy ranking reverses."""
import re

from clicomap.planning.forecast_policy_rank_evidence import reversals, trace


RANK_DATES = '예보별로 시행안 순위가 바뀐 날짜와 이유를 보여줘'
RANK_OVERVIEW = '시행안의 예보별 요약으로 돌아가기'
_PREFIX = r'(?:그럼\s*|그러면\s*)?'
_FORECAST = r'(?:예보|예측\s*방법|모델)(?:별로?|마다|에\s*따라|가\s*달라지면)\s*'
_PLAN = r'(?:(?:시행안|운영안|정책|조합)(?:의|별)?\s*)?'
_CHANGE = r'(?:바뀐|뒤집힌|달라진|역전된)'
_DETAIL = rf'{_PLAN}순위가\s*{_CHANGE}\s*(?:날짜|날)(?:과|와)?\s*(?:이유|원인)?(?:을|를)?\s*(?:보여\s*줘|알려\s*줘)(?:요)?'
_WHY = rf'(?:왜\s*)?{_PLAN}순위가\s*(?:왜\s*)?(?:바뀌|뒤집히|달라지|달라)(?:는지\s*(?:보여\s*줘|알려\s*줘)|었어|었나요|나요|요|어|져|졌어|졌나요)?'


def requested_evidence(text, previous):
    if text == RANK_OVERVIEW and (previous or {}).get('rank_evidence'):
        return {**previous, 'rank_evidence': False}
    pattern = rf'{_PREFIX}(?:{_FORECAST})' + ('?' if previous else '') + rf'(?:{_DETAIL}|{_WHY})[?!.]?'
    if re.fullmatch(pattern, text.strip()):
        return {**(previous or {}), 'rank_evidence': True}
    return None


def rank_summary(replay, rule, result):
    options = reversals(result)
    if not options:
        return '같은 관측과 경보 기준으로 비교했을 때 두 시행안의 고농도일 대응 순위가 서로 뒤집힌 예보 쌍은 없었습니다. 공동 순위는 역전에서 제외했습니다.'
    plans, methods = options[0]
    detail = trace(replay, rule, plans, methods)
    labels = {row['id']: row['label'] for row in result['records']}
    first, second = detail['margins']
    summaries = [f'{result["methods"][method]}에서는 {labels[plans[int(margin > 0)]]}이 {abs(margin)}일 앞섰습니다.'
                 for method, margin in zip(methods, (first, second), strict=True)]
    return (f'고농도일 대응 순위가 바뀌는 시행안·예보 조합이 {len(options)}개 있습니다. '
            f'첫 조합에서 {" ".join(summaries)} 순위 차이에 영향을 준 {len(detail["changes"])}일과 조치별 이유를 결과에 표시했습니다.')
