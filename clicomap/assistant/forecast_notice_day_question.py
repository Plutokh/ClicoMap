"""Resolve a notice-candidate date without altering the saved budget or schedule."""
from collections import Counter
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_advance_commitment import STATUS
from clicomap.reporting.forecast_notice_day_evidence import compare

from .forecast_missed_day_question import _choose_day, day_focus


BACK = '공지일 후보 비교로 돌아가기'
_CASE = re.compile(r'(?:공지(?:일)?\s*)?후보\s*([1-9]\d?)\s*번?(?:의|은|는|을)?\s*(.*)')
_OPEN = re.compile(r'(?:시행일|날짜)(?:별)?\s*(?:판단\s*)?근거(?:\s*보기)?[?!.]?')
_REPLY = re.compile(r'(?:으로|로|이요|요|을\s*볼게요?)?[?!.]?')


def requested(text, scope):
    if not scope or not scope.get('notice_weight'):
        return None
    if text == BACK and 'notice_day' in scope:
        return {key: value for key, value in scope.items() if key != 'notice_day'}
    previous = scope.get('notice_day')
    case = (previous or {}).get('case')
    if match := _CASE.fullmatch(text):
        case = int(match[1])
        tail = match[2]
        if _OPEN.fullmatch(tail):
            focus = {'parts': []}
        elif previous and _REPLY.fullmatch(tail):
            focus = {key: value for key, value in previous.items() if key in ('parts', 'repeat')}
        else:
            focus = day_focus(tail)
    else:
        focus = day_focus(text, previous)
    if focus is None:
        return None
    return dict(scope, notice_day=dict(focus, case=case))


def resolve(doc, current, report, focus):
    observations = report.get('observations') or {}
    if not observations or 'notice_day_context' not in current:
        raise ValueError('이 비교의 날짜별 관측과 시행 조건을 불러올 수 없습니다.')
    cases = report['cases']
    if focus.get('case') is None and len(cases) > 1:
        return dict(prompt='어느 공지일 후보의 판단을 볼까요?', candidates=cases)
    candidate = next((case for case in cases if case['index'] == (focus.get('case') or cases[0]['index'])), None)
    if candidate is None:
        return dict(prompt='현재 비교에 있는 공지일 후보 번호를 골라 주세요.', candidates=cases)
    peaks = tuple(sorted({row['peak']['date'] for row in candidate['forecasts'] if row.get('peak')}))
    day, prompt, choices = _choose_day(sorted(observations), focus, peaks, many='예보별로 놓친 최고 농도 날짜가 다릅니다.')
    if prompt:
        return dict(prompt=prompt, choices=choices, case=candidate)
    key = candidate['index'], day
    cached = current.get('_notice_day_evidence')
    if not cached or cached[0] != key:
        evidence = compare(doc, current, report, candidate, day)
        current['_notice_day_evidence'] = key, evidence
    else:
        evidence = cached[1]
    return dict(case=candidate, day=day, observed=observations[day][0], high=observations[day][1],
                evidence=evidence, notices=report['notices'])


def summarize(value, budget):
    if 'prompt' in value:
        return value['prompt']
    first = f'후보 {value["case"]["index"]}번 · 총예산 {budget:,}원. {value["day"]} 관측은 {value["observed"]:.1f}µg/m³였습니다.'
    for (_, action), group in value['evidence'].items():
        if item := next((row for row in group['models'] if row['ledger']['status'] == 'notice_cancelled'), None):
            row = item['ledger']
            refund = (f' 환급 예정액은 {row["refund_krw"]:,}원이고 예정일은 {row["refund_credit_day"]}입니다.'
                      if row['refund_krw'] else '')
            return f'{first} {item["model_label"]}에서 {RESPONSE_ACTIONS[action]} 예약은 {row["cancelled_on"]} 공지로 취소됐습니다.{refund}'
    counts = Counter(STATUS[item['ledger']['status']] for group in value['evidence'].values() for item in group['models'])
    reasons = ' · '.join(f'{status} {n}건' for status, n in counts.items())
    return f'{first} 조치별 모의 판정은 {reasons}입니다. 결과에서 당시 예보와 비용을 확인할 수 있습니다.'
