from copy import deepcopy

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_opening import split_opening
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_advance_input import KEEP, RECHECK
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.reporting.forecast_advance_commitment import ADVANCE, ON_DAY
from portfolio_support import resources


POLICY = ('충남 당진시 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응. '
          '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
          '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
          '예산 5억원, 최신 관측 유지. 분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준.')
CLOCK = '차량 운행제한은 이틀 전 관측까지, 도로 살수는 전날 관측까지 써서 비교해줘.'
TRAFFIC = '차량 운행제한은 이틀 전 확정, 예약금 1,000만 원, 취소 시 500만 원을 환급.'
WATER = '도로 살수 전날 확정, 예약금 400만원, 취소 시 200만원 환급.'
CHECK = '시행일에 전날 관측 예보로 재확인하고 기준 미달이면 취소.'


def _inputs():
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    return inputs


def _ask(state, text):
    return respond(state, text, _inputs(), today='2026-11-09')


def _view(state):
    return resolve(state['result']['document'], state['forecast_context']['replay_choice'])


def test_first_question_contract_is_separate_from_operating_and_budget_fields():
    state = _ask(None, f'{POLICY} {CLOCK} {TRAFFIC} {WATER} {CHECK}')
    assert state['result'], state['clarification']
    status, value, _ = _view(state)
    assert status == 'advance'
    assert value['recheck'] and value['amount'] == 500_000_000
    assert value['terms']['traffic'].hold_krw == 10_000_000
    assert value['terms']['water'].refund_krw == 2_000_000
    assert value['methods'][ON_DAY]['high'] == 13 and value['methods'][ADVANCE]['high'] == 12
    assert value['methods'][ADVANCE]['cancellation_cost_krw'] == 59_000_000
    assert state['result']['document']['policy_replay']['request']['budget_krw'] == 500_000_000


def test_conflicting_field_and_missing_refund_keep_other_inputs_for_short_answers():
    clauses = ('차량 운행제한 이틀 전 확정, 예약금 1천만원, 예약금 900만원, 취소 시 500만원 환급. '
               '도로 살수 전날 확정, 예약금 400만원.')
    state = _ask(None, f'{POLICY} {CLOCK} {clauses} {CHECK}')
    assert not state['result']
    assert state['clarification']['prompt'].startswith('차량 운행제한의 예약금')
    draft = state['forecast_context']['replay_action_rule_draft']['advance']
    assert draft['terms']['traffic'] == {'lead_days': 2, 'refund_krw': 5_000_000}
    state = _ask(state, '1천만원')
    assert not state['result']
    assert state['clarification']['prompt'].startswith('도로 살수 취소 시')
    assert state['forecast_context']['replay_action_rule_draft']['advance']['terms']['water']['hold_krw'] == 4_000_000
    state = _ask(state, '200만원 환급')
    assert state['result'], state['clarification']
    assert _view(state)[1]['methods'][ADVANCE]['refunded_krw'] == 59_000_000


def test_explicit_goal_needs_funding_confirmation_and_a_sealed_local_followup(monkeypatch):
    goal = '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?'
    state = _ask(None, f'{POLICY} {CLOCK} {TRAFFIC} {WATER} {CHECK} {goal}')
    assert state['result'] and '마지막 지급액만' in state['messages'][-1]['content']
    frozen = deepcopy(state['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('The signed forecast is sufficient for this follow-up')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    answer = respond(state, CONFIRM_LAST, _inputs(), today='2026-11-09', use_llm=True, config=object())
    assert answer['result'] == frozen and '최소 예산' in answer['messages'][-1]['content']
    status, value, _ = _view(answer)
    assert status == 'advance'
    assert value['target'] == 5 and value['max_ordinary'] == 12
    assert value['methods'][ADVANCE]['intervals'][0][0] == 200_000_000


def test_missing_or_late_clock_and_conflicting_recheck_are_explicitly_confirmed():
    later = '차량 운행제한은 전날 관측까지, 도로 살수는 전날 관측까지 써서 비교해줘.'
    state = _ask(None, f'{POLICY} {later} {TRAFFIC} {WATER} {CHECK} {KEEP}.')
    assert not state['result']
    assert set(state['clarification']['choices']) == {KEEP, RECHECK}
    state = _ask(state, RECHECK)
    assert not state['result']
    assert state['clarification']['choices'] == ['차량 운행제한은 이틀 전 관측까지']
    state = _ask(state, state['clarification']['choices'][0])
    assert state['result'] and _view(state)[0] == 'advance'


def test_quoted_contract_cannot_change_policy_or_enable_advance_comparison():
    draft, operating = split_opening(f'{POLICY} “{TRAFFIC} {CHECK}”')
    assert draft is None
    assert '“' in operating


def test_cancellation_fee_or_prohibition_is_not_taken_as_permission_to_cancel():
    for ending in ('하루 전에 취소는 안 됩니다.', '하루 전에 취소할 수 없어요.', '하루 전에 취소 수수료 200만원.'):
        draft, _ = split_opening(f'예보를 보고 이틀 전에 예약하고 {ending}')
        assert draft is None


def test_unassigned_booking_keeps_timing_and_payment_until_the_action_is_named():
    state = _ask(None, '울산 남구입니다. 예보를 보고 조치비 일부를 미리 지불합니다. '
                 '2025년 12월에 이틀 전에 예약하고 하루 전에 취소할 수 있을 때 실제 지출이 얼마인가요?')
    context = state['forecast_context']
    assert context['replay_fields']['window'] == ['2025-12-01', '2025-12-31']
    scope = context['replay_action_rule_draft']['advance']
    assert scope['unassigned_booking'] == dict(lead_days=2, cancel_before_service_days=1)
    assert scope['terms'] == {} and '환급' not in state['clarification']['prompt']

    state = _ask(state, '예약금은 500만원이고 시행비에 포함됩니다.')
    context = state['forecast_context']
    scope = context['replay_action_rule_draft']['advance']
    assert '예약금 5,000,000원' in state['clarification']['prompt']
    assert scope['unassigned_booking']['hold_krw'] == 5_000_000
    assert 'budget_krw' not in context['replay_fields']

    state = _ask(state, '차량 운행제한')
    context = state['forecast_context']
    scope = context['replay_action_rule_draft']['advance']
    assert context['replay_fields']['action_ids'] == ['traffic']
    assert scope['terms']['traffic'] == dict(lead_days=2, hold_krw=5_000_000)
    assert scope['cancel_before_service_days'] == 1
    assert 'recheck' not in scope and not state['result']


def test_common_reservation_phrasing_reuses_the_existing_calculation():
    terms = '차량 운행제한 이틀 전에 예약, 취소 시 500만원을 환급.'
    state = _ask(None, f'{POLICY} {CLOCK} {terms} {WATER} {CHECK}')
    assert not state['result']
    assert state['clarification']['prompt'].startswith('차량 운행제한의 예약금')
    state = _ask(state, '예약금은 1천만원이고 시행비에 포함됩니다.')
    assert state['result'], state['clarification']
    status, result, _ = _view(state)
    assert status == 'advance' and result['terms']['traffic'].lead_days == 2
    assert result['terms']['traffic'].hold_krw == 10_000_000
    assert result['terms']['traffic'].refund_krw == 5_000_000
    assert result['methods'][ADVANCE]['cancellation_cost_krw'] == 59_000_000


def test_deadline_has_to_be_resolved_before_running_the_archived_comparison():
    terms = ('차량 운행제한 이틀 전에 예약하고 하루 전에 취소할 수 있습니다, '
             '예약금 1천만원, 취소 시 500만원 환급.')
    state = _ask(None, f'{POLICY} {CLOCK} {terms} {WATER}')
    assert not state['result']
    assert state['clarification']['choices'] == [RECHECK, KEEP]
    assert '시행 1일 전 취소 조건' in state['clarification']['prompt']
    state = _ask(state, RECHECK)
    assert state['result'], state['clarification']
    assert _view(state)[0] == 'advance'
