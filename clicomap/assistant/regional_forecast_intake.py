"""Regional evidence selection with independent unresolved conversation fields."""
from copy import deepcopy
import re

from clicomap.data_access.regional_forecast import supports, START, END
from clicomap.planning import forecast_input_clock as clock
from clicomap.planning import regional_forecast_focus as focus
from clicomap.planning import forecast_decision as decision

from . import forecast_uncertainty_intake as uncertainty


COST_REQUEST = r'계산\s*(?:시간|비용)|추론\s*(?:시간|비용)|연산\s*비용'
QUALITY_REQUEST = r'정확도|오차|포함률|구간\s*(?:점수|폭)|범위\s*폭|과소|과대|편향'


def _requests(pattern, text):
    return any(not re.match(r'\s*(?:은|는|을|를|도)?\s*(?:빼|제외|말고|비교하지)', text[match.end():])
               for match in re.finditer(pattern, text))


def _requests_tradeoff(text):
    return _requests(COST_REQUEST, text) and _requests(f'{QUALITY_REQUEST}|{decision.REQUEST}', text)


def resolve_region(text, regions):
    from .forecast_review_intake import resolve_region as common
    from .novice_language import InputIssue
    expanded = text.replace('충남', '충청남도').replace('전남', '전라남도')
    region, issue = common(expanded, regions)
    aggregate = bool(re.search(r'(?:검증한\s*)?6\s*(?:개\s*)?(?:사례\s*)?지역\s*전체', text))
    if aggregate:
        if region or issue: return None, InputIssue('검증한6지역 전체와 특정 지역 중 공간 범위를 하나로 알려주세요.', 'region')
        return 'SIX_CASES', None
    if re.search(r'전국|전\s*지역|모든\s*지역', text):
        return None, InputIssue('이번 근거는 검증한6지역의 사례이며 전국 대표 결과가 아닙니다. 특정 시군구나 검증한6지역 전체를 선택해 주세요.', 'region')
    if not region and re.search(r'(?:울산|부산)(?:광역시)?\s*전체', text):
        return None, InputIssue('시 전체를 특정 구나6사례 지역으로 대신 계산하지 않습니다. 비교할 구를 알려주세요.', 'region')
    return region, issue


def should_handle(state, text, resources):
    context = state.get('forecast_context', {})
    region, issue = resolve_region(text, resources.get('regions', []))
    if uncertainty.requested(text) or context.get('review_display') == 'uncertainty': return True
    if _requests_tradeoff(text): return True
    if supports(region): return True
    if region:
        if context.get('review_display') == 'tradeoff' and not _requests(QUALITY_REQUEST, text):
            return True
        if not decision.recognizes(text) and re.search(r'평균\s*오차|예측\s*오차|정확도|포함률|과소|과대|그래프', text): return False
        return bool(context.get('review_regional_mode') and (decision.recognizes(text) or context.get('review_display') == 'decision'))
    if context.get('review_regional_mode'):
        if not supports(context.get('region')) and re.search(r'평균\s*오차|예측\s*오차|정확도|포함률|과소|과대|그래프', text): return False
        return True
    return supports(context.get('region'))


def respond(state, text, resources, say):
    from .forecast_review_intake import period
    context = state['forecast_context']; context.update(topic='review', review_clock_mode=True, review_regional_mode=True)
    context.pop('navigate', None)
    issues = deepcopy(context.get('review_issues', {}))
    for auto in ('availability', 'cost'): issues.pop(auto, None)
    region, region_issue = resolve_region(text, resources.get('regions', []))
    if region: context['region'] = region; issues.pop('region', None)
    elif region_issue: context.pop('region', None); issues['region'] = str(region_issue)
    window, date_issue = period(text, context.get('review_window'))
    years = {int(y) for y in re.findall(r'(20\d{2})\s*년', text)}
    if window and any(not int(window[0][:4]) <= y <= int(window[1][:4]) for y in years):
        window = None; date_issue = '서로 다른 평가 연도입니다. 비교할 연속 기간 하나의 시작·종료를 알려주세요. 한 연도만 골라 계산하지 않습니다.'
    if window: context['review_window'] = list(window); issues.pop('date', None)
    elif date_issue: context.pop('review_window', None); issues['date'] = date_issue
    if re.search(r'PM\s*10|NOx|NO2|SOx|SO2|CO2|NH3|VOC', text, re.I):
        issues['pollutant'] = '이 원장은PM2.5 관측·예측입니다. 다른 물질을PM2.5 점수로 대신 답하지 않습니다. 비교할 물질을 확인해 주세요.'
    elif re.search(r'PM\s*2[.]5|초미세먼지', text, re.I): issues.pop('pollutant', None)
    interval = re.search(r'(\d+(?:[.]\d+)?)\s*%\s*(?:예측\s*)?(?:구간|범위|신뢰)|(?:구간|범위|신뢰)[^\n\d]{0,8}(\d+(?:[.]\d+)?)\s*%', text)
    contrast_requested = uncertainty.requested(text)
    if interval and (not contrast_requested or re.search(r'예측\s*(?:구간|범위)', text)):
        if float(next(x for x in interval.groups() if x is not None)) == 90: issues.pop('interval', None)
        else: issues['interval'] = '이번 원장은 목표90% 범위만 보정·검증했습니다. 다른 포함 수준을 임의로 만들지 않습니다.90% 범위로 볼지 확인해 주세요.'
    elif re.search(r'90\s*%\s*기준', text): issues.pop('interval', None)
    setting, clock_stated, clock_issue = clock.interpret(text, context.get('input_clock') or dict(clock.DEFAULT, horizon=1))
    if setting: context['input_clock'] = setting
    if clock_stated: issues.pop('clock', None)
    if clock_issue: issues['clock'] = clock_issue
    previous = context.get('review_focus')
    if previous and previous.get('reference') not in focus.METHODS:
        had_analysis = any(h.get('result', {}).get('kind') == 'forecast_review' for h in state.get('history', []))
        explicit_method = any(re.search(r'Timestral|기존|회귀|모델|출력부', m['content'], re.I) for m in state.get('messages', []) if m['role'] == 'user')
        if not had_analysis and not explicit_method: previous = None
    value, stated, new_issues = focus.interpret(text, previous)
    context['review_focus'] = value
    for key in stated: issues.pop(key, None)
    issues.update(new_issues)
    event, event_stated, event_issue = decision.interpret(text, context.get('review_decision'), focus=value, criteria_stated='criteria' in stated)
    context['review_decision'] = event
    if event_stated: issues.pop('decision', None)
    if event_issue: issues['decision'] = event_issue
    wants_cost = _requests(COST_REQUEST, text)
    wants_alerts = _requests(decision.REQUEST, text)
    if contrast_requested:
        context['review_display'] = 'uncertainty'
    elif text == uncertainty.BACK:
        context['review_display'] = 'accuracy'
    elif _requests_tradeoff(text):
        context['review_display'] = 'tradeoff'
    elif wants_alerts or (event_stated and context.get('review_display') not in ('tradeoff', 'uncertainty')):
        context['review_display'] = 'decision'
    elif wants_cost: context['review_display'] = 'compute_cost'
    elif {'measure', 'view'} & stated and context.get('review_display') != 'uncertainty': context['review_display'] = 'accuracy'
    context.setdefault('review_display', 'accuracy')
    pair = None
    if context['review_display'] == 'uncertainty':
        pair, issue = uncertainty.models(text, context.get('review_model_pair', ()))
        context['review_model_pair'] = pair
        if issue: issues['pair'] = issue
        else:
            issues.pop('pair', None)
            if '검증 원장이 없습니다' not in issues.get('reference', ''):
                issues.pop('reference', None)
            value['reference'] = pair[0]
            if 'selected_weather' in pair and context['input_clock']['horizon'] == 2:
                issues['availability'] = '기존 기상 예보는 전날 관측까지의 원장만 있습니다. 전날 기준이나 다른 예보를 선택해 주세요.'
    else:
        issues.pop('pair', None)
    if not context.get('region'): issues.setdefault('region', '어느 시도·시군구의 예측을 볼까요? 검증한6지역 전체도 선택할 수 있습니다.')
    elif not supports(context['region']):
        if context['review_display'] == 'tradeoff':
            issues['availability'] = '오차·구간·경보·추론시간을 한 표에서 비교하는 원장은 검증한 6개 지역에 있습니다. 이 지역을 유지하려면 예측 오차만 볼지, 비교 지역을 바꿀지 알려주세요.'
        else:
            issues['availability'] = '이 지역의 경보·자료 지연 원장은 아직 연결하지 않았습니다. 검증한6지역의 값으로 대신 답하지 않습니다.'
    if not context.get('review_window'): issues.setdefault('date', '비교할 기간을 알려주세요. 이6지역은2025-01-01~2026-04-30의 후향 자료를 보유합니다.')
    else:
        start, end = context['review_window']
        if start < START or end > END: issues['availability'] = f'이6지역은{START}~{END}의 예측·관측 쌍을 보유합니다. 요청 기간을 잘라 계산하지 않습니다. 비교할 기간을 다시 알려주세요.'
    if value['reference'] == 'selected_weather' and context['input_clock']['horizon'] == 2:
        issues['availability'] = '기존 기상 선택의 검증 원장은 전날 관측까지 사용하는 조건만 있습니다. 이틀 전 조건을 다른 모델로 대신 계산하지 않습니다. 전날 관측으로 바꾸거나 비교 모델을 명시해 주세요.'
    if context['review_display'] == 'compute_cost' and value['reference'] == 'selected_weather':
        issues['cost'] = '기존 기상 모형은 저장 예측을 재생해 이번 추론시간을 측정하지 않았습니다. 시간이 측정된Timestral·비선형 회귀·선형 회귀·최신 관측 유지 중 방법을 고르거나 정확도 보기로 바꿔주세요.'
    context['review_issues'] = issues
    if issues:
        order = ('region', 'date', 'pollutant', 'clock', 'reference', 'pair', 'criteria', 'decision', 'interval', 'availability', 'cost')
        choices = ['점예측 기준으로 검토할게', '상한 기준으로 검토할게'] if 'decision' in issues else []
        if 'clock' in issues: choices = ['전날 관측까지 사용할게', '하루 지연으로 볼게']
        return say(state, ' '.join(issues[k] for k in order if k in issues), choices)
    try:
        from clicomap.reporting.regional_forecast import build
        state['result'] = build(context['region'], *context['review_window'], text, input_clock=context['input_clock'],
            focus=value, decision=event, display_intent=context['review_display'], **({'contrast': pair} if pair else {}))
    except (ValueError, OSError, KeyError, TypeError) as exc: return say(state, str(exc))
    context.pop('legacy_focus_source', None); context.pop('focus_issue', None)
    state['clarification'] = None
    state['messages'].append(dict(role='assistant', content=state['result']['summary'])); state['messages'] = state['messages'][-40:]
    return state
