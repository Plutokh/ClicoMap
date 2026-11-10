"""Clarify the notice candidate, forecast pair and exact budget before comparing."""
import re

from clicomap.reporting.forecast_notice_operation import build

from . import forecast_notice_response_weight_input as weights


_CASE = re.compile(r'(?:공지일\s*)?후보\s*([1-9]\d?)\s*번(?:에서|의|은|는|으로)?\s*(.*)')
_REPLY = re.compile(r'(?:이요|요)?[?!.]?')
EXPAND = '같은 후보 예보별 비교'


def requested(text, previous):
    from .forecast_operation_question import requested as operation

    if match := _CASE.fullmatch(text):
        old = (previous or {}).get('forecast_operation_pair')
        if old and previous.get('notice_scope') and _REPLY.fullmatch(match[2]):
            return dict(old, case=int(match[1]))
        if match[2] and (scope := operation(match[2], previous)) and not scope.get('from_base'):
            return dict(scope, case=int(match[1]))
    return None


def prepare(doc, settings, previous, original, resolver, budget_reply=None):
    active = (original or {}).get('notice_scope') or previous or {}
    parent = active['previous_choice'] if active.get('notice_weight') else active
    if not weights.supports(parent):
        return None
    case = settings.get('case') or (original or {}).get('forecast_operation_pair', {}).get('case')
    if case is None:
        case = (active.get('notice_day') or {}).get('case')
    settings['case'] = case
    scope = dict(ratio=None, issue=None, notice_operation=settings)
    if budget_reply is not None:
        scope.update(notice_amount=budget_reply['notice_amount'], budget_issue=budget_reply['budget_issue'])
    return weights.prepare(doc, scope, parent, active, resolver)


def resolve(doc, current, report, settings):
    cases = report['cases']
    number = settings.get('case')
    if number is None and len(cases) != 1:
        return dict(prompt='어느 공지일 후보에서 두 예보의 대응을 비교할까요?', candidates=cases)
    case = next((row for row in cases if row['index'] == number), None) if number is not None else cases[0]
    if case is None:
        return dict(prompt='현재 비교에 있는 공지일 후보 번호를 골라 주세요.', candidates=cases)
    options = tuple(row['model'] for row in case['forecasts'] if row['model'])
    pair = settings['models']
    if len(options) < 2:
        return dict(prompt='이 후보에 대해 같은 공지일을 여러 예보로 계산해 주세요.', expand=True, case=case)
    if settings['issue'] or len(pair) != 2 or not set(pair) <= set(options):
        return dict(prompt=settings['issue'] or '이 공지일 후보에 계산된 예보 두 가지를 골라 주세요.',
                    options=options, proposed=pair, case=case)
    key = case['index'], tuple(pair)
    cached = current.get('_notice_operation')
    if cached is None or cached[0] != key:
        cached = key, build(doc, current, report, case, pair)
        current['_notice_operation'] = cached
    return dict(result=cached[1], case=case, candidates=cases)


def summarize(value):
    if 'prompt' in value:
        return value['prompt']
    report = value['result']
    a, b = report['cases']
    return (f'공지일 후보 {report["case"]}번 · 총예산 {report["budget"]:,}원. '
            f'고농도일 {report["high"]}일 중 {a["name"]}은 {a["served"]}일, {b["name"]}은 {b["served"]}일에 '
            f'모의 대응했습니다. 조치별 판정이나 비용이 달라진 기록은 {len(report["changed"])}건입니다. '
            '예보 정확도는 사용한 관측 시점별로 확인할 수 있습니다.')
