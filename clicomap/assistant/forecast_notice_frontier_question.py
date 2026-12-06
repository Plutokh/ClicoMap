"""Handle priority and evidence follow-ups without changing a saved notice plan."""
import re

from clicomap.reporting.forecast_notice_frontier import LABELS, build, failure_label, model_label

from . import forecast_notice_response_weight_input as weights


OPEN = '공지일 후보의 대응·비용 절충 비교'
BACK = '절충 비교 전 결과로 돌아가기'
ALL = '세 기준 함께 보기'
ALL_MODELS = '모든 예보에서 비교'
_CASE = re.compile(r'(?:왜\s*)?(?:공지일\s*)?후보\s*([1-9]\d{0,2})\s*번(?:은|이|의|을)?\s*'
                   r'(?:왜\s*)?(?:제외(?:됐어|된\s*이유)?|자세히|근거(?:\s*보기)?|보기)?[?!.]?')
_EDIT = re.compile(r'새\s*질문|처음부터|다른\s*정책|20\d{2}(?:\s*년|-)|\d{1,2}\s*월|'
                   r'\d\s*(?:일\s*(?:이상|이하|더)|억|만원|원)|(?:최소|최대)\s*\d+\s*일|'
                   r'목표\s*(?:를|을)?\s*(?:풀|완화|바꾸|변경)|'
                   r'지급일|시행\s*기간|운영\s*요일|조치\s*(?:추가|제외)|비교\s*말고')
_QUALITY = re.compile(r'정확도|오차|포함률|구간\s*점수|과소\s*예측|추론|CPU|GPU', re.I)
_WHICH_FORECAST = re.compile(r'어떤\s*(?:예보|모델)|(?:예보|모델)(?:는|가|이)\s*(?:[?!.]?$|뭐|무엇|어느)')
_TRADE = re.compile(r'절충|파레토|가성비|비용\s*대비|예산\s*대비|가장\s*(?:유리|나은|좋은|저렴)|'
                    r'(?:어느|어떤)\s*(?:공지일\s*)?(?:후보|조합|공지일)|함께\s*비교|후보[^.?!]*최적')
_PRIORITIES = {
    'high': r'고농도(?:일)?\s*(?:대응(?:일)?|시행)[^.?!]{0,14}(?:우선|늘|최대|더\s*많)|놓치는\s*날[^.?!]{0,10}(?:최소|줄)',
    'ordinary': r'평상시\s*(?:시행|대응)[^.?!]{0,14}(?:우선|적|최소|줄)',
    'cost': r'(?:순집행액|집행액|비용)[^.?!]{0,14}(?:우선|최소|덜|적|낮|줄)|가장\s*저렴|최저\s*비용',
}
_MODEL_ONLY = re.compile(r'기준으로|에서만|예보만|(?:으로|로)\s*(?:보면|비교)')


def _active(choice):
    choice = choice or {}
    return choice.get('frontier_scope') or choice.get('notice_scope') or choice


def requested(text, choice):
    from .forecast_operation_question import _UNKNOWN
    from .forecast_policy_replay import MODEL_TEXT

    active = _active(choice)
    parent = active.get('previous_choice') if active.get('notice_weight') else active
    if not weights.supports(parent):
        return None
    old = active.get('frontier')
    if old is not None and text == BACK:
        return {'back': True}
    if _EDIT.search(text) or _QUALITY.search(text) or _WHICH_FORECAST.search(text):
        return None
    if old is not None and (case := _CASE.fullmatch(text)):
        return dict(old, case=int(case[1]))
    labels = {label: key for key, label in LABELS.items()}
    aims = [key for key, pattern in _PRIORITIES.items() if re.search(pattern, text)]
    pick = labels.get(text)
    scoped = bool(_MODEL_ONLY.search(text))
    models = [key for key, pattern in MODEL_TEXT.items() if re.search(pattern, text, re.I)] if scoped else []
    unfamiliar = bool(scoped and _UNKNOWN.search(text))
    if not (text == OPEN or _TRADE.search(text) or aims or pick or old is not None and (models or unfamiliar or text in (ALL, ALL_MODELS))):
        return None
    scope = dict(old or {}, case=None)
    if pick or aims or text in (OPEN, ALL) or old is None:
        scope['priority'] = pick or (aims[0] if len(aims) == 1 else None)
    if text == ALL_MODELS:
        scope.update(model=None, model_issue=False)
    elif models or unfamiliar:
        scope.update(model=models[0] if len(models) == 1 and not unfamiliar else None,
                     model_issue=len(models) != 1 or unfamiliar)
    return scope


def prepare(doc, choice, settings, resolver, reply=None):
    active = _active(choice)
    parent = active['previous_choice'] if active.get('notice_weight') else active
    scope = dict(ratio=None, issue=None, frontier=settings)
    if reply is not None:
        scope.update(notice_amount=reply['notice_amount'], budget_issue=reply['budget_issue'])
    return weights.prepare(doc, scope, parent, active, resolver)


def resolve(report, scope):
    available = tuple(report['models'] or (None,))
    model = scope.get('model')
    if scope.get('model_issue') or model is not None and model not in available:
        return dict(prompt='현재 후보에 계산된 예보 한 가지 또는 모든 예보를 골라 주세요.', available=available)
    result = build(report, model, scope.get('priority'))
    number = scope.get('case')
    if number is not None and number not in result['rows']:
        return dict(result=result, prompt='현재 비교에 표시된 공지일 후보 번호를 골라 주세요.')
    return dict(result=result, case=number)


def summarize(value):
    if 'prompt' in value:
        return value['prompt']
    result = value['result']
    lead = f'총예산 {result["budget"]:,}원에서 '
    if (number := value['case']) is not None:
        row = result['rows'][number]
        if not row['feasible']:
            why = failure_label(row)
            return f'{lead}후보 {number}번은 기존 대응 목표를 모두 충족하지 못했습니다.' + (f' {why}입니다.' if why else '')
        if witness := row['dominators']:
            return (f'{lead}후보 {witness[0]}번을 대신 검토할 수 있습니다. 비교한 각 예보에서 고농도 대응일은 같거나 더 많고, '
                    '평상시 시행일과 순집행액은 같거나 더 적었습니다. 예보별 차이를 결과에 표시했습니다.')
        return f'{lead}후보 {number}번은 절충 후보입니다. 비교한 예보별 대응일과 순집행액을 열었습니다.'
    frontier = result['frontier']
    if not frontier:
        return f'{lead}기존 대응 목표를 모두 충족한 후보가 없습니다.'
    lead += f'세 기준을 함께 비교했을 때 남는 공지일 후보는 {len(frontier)}개입니다.'
    if result['priority']:
        best = result['best']
        row = result['rows'][best[0]]
        field = result['priority']
        target = row['bounds'][field][field != 'high']
        label = f'최소 고농도 대응 {target}일' if field == 'high' else (
            f'최대 평상시 시행 {target}일' if field == 'ordinary' else f'최대 순집행액 {target:,}원')
        names = ' · '.join(f'{index}번' for index in best[:3])
        more = f' 외 {len(best) - 3}개' if len(best) > 3 else ''
        scope = model_label(result['models'][0]) if len(result['models']) == 1 else '비교한 예보 중 가장 불리한 값 기준'
        return f'{lead} {LABELS[field]}에서는 {names}{more}가 {label}로 가장 유리했습니다. ({scope})'
    if len(frontier) > 1 and result['profile_count'] == 1:
        details = {True: ' 시행일과 예약·집행·환급 기록도 같습니다.', False: ' 날짜별 시행 또는 비용 기록에는 차이가 있습니다.'}
        return f'{lead} 이 후보들은 비교한 모든 예보에서 세 지표가 같았습니다.' + details.get(result['same_records'], '')
    if len(frontier) > 1:
        return f'{lead} 고농도 대응을 늘리는 것과 평상시 시행·비용을 줄이는 것 중 무엇을 우선할까요?'
    return f'{lead} 비교한 예보와 세 기준에서 {frontier[0]}번이 남았습니다.'
