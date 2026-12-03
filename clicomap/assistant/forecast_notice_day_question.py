"""Resolve a notice-candidate date without altering the saved budget or schedule."""
from collections import Counter
import re

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS
from clicomap.reporting.forecast_advance_commitment import STATUS
from clicomap.reporting.forecast_notice_day_evidence import compare

from . import forecast_operation_cash_question as cash
from .forecast_missed_day_question import DAY, REPLY, _choose_day, day_focus


BACK = '공지일 후보 비교로 돌아가기'
CASH = '확정·시행 전 예산 근거 보기'
_CASE = re.compile(r'(?:공지(?:일)?\s*)?후보\s*([1-9]\d?)\s*번?(?:에서|의|은|는|을)?\s*(.*)')
_OPEN = re.compile(r'(?:시행일|날짜)(?:별)?\s*(?:판단\s*)?근거(?:\s*보기)?[?!.]?')
_REPLY = re.compile(r'(?:으로|로|이요|요|을\s*볼게요?)?[?!.]?')

_ACTIONS = {name: key for key, name in RESPONSE_ACTIONS.items()}
_ACTION_CASH = re.compile(rf'(?P<day>{DAY})(?:에|은|는)?\s*(?P<action>{"|".join(map(re.escape, _ACTIONS))})'
                          r'(?:의)?\s*예산\s*흐름(?:\s*(?:보기|알려\s*줘(?:요)?))?[?!.。？！]?')
_REFUND = re.compile(r'(?:(?:그럼|그러면)\s*)?(?:취소(?:된|한)?\s*)?'
                     r'(?:예약금|환급(?:금|액)?|돌려받는\s*돈)(?:은|는|이|을)?\s*'
                     r'(?:언제\s*(?:들어와|입금돼|돌아와|받아|돌려받아)|얼마(?:를)?\s*(?:돌려받아|환급받아))'
                     r'(?:요)?[?!.。？！]?')
_ACTION_REFUND = re.compile(rf'(?P<day>{DAY})(?:에|은|는)?\s*(?P<action>{"|".join(map(re.escape, _ACTIONS))})'
                           r'(?:의)?\s*환급\s*근거(?:\s*보기)?[?!.。？！]?')


def requested(text, scope):
    if not scope or not scope.get('notice_weight'):
        return None
    if text == BACK and 'notice_day' in scope:
        return {key: value for key, value in scope.items() if key != 'notice_day'}
    previous = scope.get('notice_day')
    case = (previous or {}).get('case')
    if match := _CASE.fullmatch(text):
        case, text = int(match[1]), match[2]
        if previous and _REPLY.fullmatch(text):
            focus = {key: value for key, value in previous.items() if key in ('parts', 'repeat', 'cash', 'models', 'action', 'refund')}
            return dict(scope, notice_day=dict(focus, case=case))
    if _REFUND.fullmatch(text):
        focus = {key: value for key, value in (previous or {}).items() if key in ('parts', 'repeat', 'models', 'action')}
        focus.setdefault('parts', [])
        if not focus['parts'] and (previous or {}).get('resolved'):
            focus['repeat'] = previous['resolved']
        focus['refund'] = True
    elif selected := _ACTION_REFUND.fullmatch(text):
        focus = dict(parts=list(map(int, re.findall(r'\d+', selected['day']))), refund=True,
                     action=_ACTIONS[selected['action']])
    elif text in (CASH, cash.OPEN):
        focus = {'parts': [], 'cash': True}
    elif selected := _ACTION_CASH.fullmatch(text):
        focus = dict(parts=list(map(int, re.findall(r'\d+', selected['day']))), cash=True,
                     action=_ACTIONS[selected['action']])
    elif focus := cash.requested(text, previous if (previous or {}).get('cash') or not REPLY.fullmatch(text) else None):
        focus = {key: value for key, value in focus.items() if key in ('parts', 'repeat')}
        focus.setdefault('parts', [])
        if not focus['parts'] and previous and previous.get('resolved'):
            focus['repeat'] = previous['resolved']
        focus['cash'] = True
        if (previous or {}).get('action'):
            focus['action'] = previous['action']
    elif _OPEN.fullmatch(text) and match:
        focus = {'parts': []}
    else:
        focus = day_focus(text, previous)
    if focus is None:
        return None
    if previous and previous.get('models'):
        focus['models'] = previous['models']
    return dict(scope, notice_day=dict(focus, case=case))


def from_operation(text, previous):
    if not previous or not previous.get('notice_scope'):
        return None
    settings = previous['forecast_operation_pair']
    scope = {key: value for key, value in previous['notice_scope'].items() if key != 'notice_operation'}
    scope['notice_day'] = {'case': settings.get('case'), 'models': settings['models']}
    detail = requested(text, scope)
    if detail and (detail.get('notice_day') or {}).get('cash'):
        return dict(detail, response_weight=True, notice_return=previous)
    return None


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
    action = focus.get('action')
    if action and action not in current['notice_day_context']['action_clocks']:
        return dict(prompt=f'이 후보에는 {RESPONSE_ACTIONS[action]}이 포함되어 있지 않습니다. 비교한 조치의 날짜를 알려주세요.',
                    case=candidate)
    models = focus.get('models') or None
    if models and not set(models) <= {row['model'] for row in candidate['forecasts']}:
        return dict(prompt='선택한 예보를 모두 계산한 공지일 후보를 골라 주세요.', candidates=cases)
    peaks = tuple(sorted({row['peak']['date'] for row in candidate['forecasts'] if row.get('peak')}))
    if focus.get('cash') and not focus['parts'] and focus.get('repeat') not in observations:
        return dict(prompt='어느 시행일의 예산 흐름을 볼까요?', choices=sorted(observations), case=candidate)
    if focus.get('refund') and not focus['parts'] and focus.get('repeat') not in observations:
        return dict(prompt='어느 시행일의 환급을 볼까요?', choices=sorted(observations), case=candidate)
    day, prompt, choices = _choose_day(sorted(observations), focus, peaks, many='예보별로 놓친 최고 농도 날짜가 다릅니다.')
    if prompt:
        return dict(prompt=prompt, choices=choices, case=candidate)
    key = candidate['index'], day, tuple(models or ())
    cached = current.get('_notice_day_evidence')
    if not cached or cached[0] != key:
        evidence = compare(doc, current, report, candidate, day, models)
        current['_notice_day_evidence'] = key, evidence
    else:
        evidence = cached[1]
    if focus.get('refund') and action is None:
        refundable = [key[1] for key, group in evidence.items() if any(row['ledger']['refund_krw'] for row in group['models'])]
        if len(refundable) > 1:
            return dict(prompt='어느 조치의 환급을 확인할까요?', case=candidate,
                        choices=[f'{day} {RESPONSE_ACTIONS[key]} 환급 근거' for key in refundable])
        action = refundable[0] if refundable else None
    return dict(case=candidate, day=day, observed=observations[day][0], high=observations[day][1],
                evidence=evidence, notices=report['notices'], cash=bool(focus.get('cash')), action=action, refund=bool(focus.get('refund')))


def summarize(value, budget):
    if 'prompt' in value:
        return value['prompt']
    first = f'후보 {value["case"]["index"]}번 · 총예산 {budget:,}원. {value["day"]} 관측은 {value["observed"]:.1f}µg/m³였습니다.'
    if value.get('cash'):
        from clicomap.reporting.forecast_notice_cash_evidence import summary

        return f'{first} {summary(value["evidence"], value.get("action"))}'
    if value.get('refund'):
        groups = [group for (_, key), group in value['evidence'].items() if value.get('action') in (None, key)]
        rows = [item for group in groups for item in group['models']]
        if not any(row['ledger']['refund_krw'] for row in rows):
            return f'{first} 이 시행일 기록에는 환급 예정액이 없습니다.'
        refunds = {(row['ledger']['refund_krw'], row['ledger'].get('refund_credit_day')) for row in rows}
        if len(refunds) == 1:
            amount, when = next(iter(refunds))
            return f'{first}\n\n- 모의 환급액: {amount:,}원\n- 입금 예정일: {when}'
        return first+'\n\n'+'\n'.join(f'- {row["model_label"]}: '+(
            f'{row["ledger"]["refund_krw"]:,}원 · 모의 입금 예정일 {row["ledger"]["refund_credit_day"]}'
            if row['ledger']['refund_krw'] else '환급 예정액 없음') for row in rows)
    for (_, action), group in value['evidence'].items():
        if item := next((row for row in group['models'] if row['ledger']['status'] == 'notice_cancelled'), None):
            row = item['ledger']
            refund = (f' 환급 예정액은 {row["refund_krw"]:,}원이고 예정일은 {row["refund_credit_day"]}입니다.'
                      if row['refund_krw'] else '')
            return f'{first} {item["model_label"]}에서 {RESPONSE_ACTIONS[action]} 예약은 {row["cancelled_on"]} 공지로 취소됐습니다.{refund}'
    counts = Counter(STATUS[item['ledger']['status']] for group in value['evidence'].values() for item in group['models'])
    reasons = ' · '.join(f'{status} {n}건' for status, n in counts.items())
    return f'{first} 조치별 모의 판정은 {reasons}입니다. 결과에서 당시 예보와 비용을 확인할 수 있습니다.'
