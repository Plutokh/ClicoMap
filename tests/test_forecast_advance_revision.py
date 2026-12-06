import csv
from copy import deepcopy
from datetime import date, timedelta
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.assistant.forecast_advance_input import CLEAR_CHANGES
from clicomap.assistant.forecast_advance_revision_input import header
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.dashboard.forecast_advance_view import export
from clicomap.planning.forecast_advance_commitment import Revision, Service, Terms, replay
from clicomap.reporting.forecast_advance_commitment import ADVANCE, ON_DAY, UNCHANGED
from portfolio_support import resources


def _days():
    start = date(2026, 2, 28)
    dates = [start + timedelta(days=i) for i in range(4)]
    return [Service(day.isoformat(), 'traffic', True, i >= 2, True, (day-timedelta(days=2)).isoformat(), i >= 2)
            for i, day in enumerate(dates)]


def test_effective_basis_preserves_terms_across_confirmation_and_settlement():
    costs = {'traffic': 14}
    terms = {'traffic': Terms(2, 10, 3)}
    decision = replay(_days(), terms, costs, 30, changes=[Revision('traffic', '2026-03-01', 'decision', 6, 5)])
    service = replay(_days(), terms, costs, 30, changes=[Revision('traffic', '2026-03-01', 'service', 6, 5)])
    old = decision['rows'][2]
    new = service['rows'][2]
    assert old['decision_day'] == new['decision_day'] == '2026-02-28'
    assert (old['hold_krw'], old['refund_krw'], old['applied_revisions']) == (10, 3, [])
    assert (new['hold_krw'], new['refund_krw'], new['applied_revisions']) == (6, 5, [('2026-03-01', 'service')])
    assert decision['rows'][3]['applied_revisions'] == [('2026-03-01', 'decision')]
    assert decision['cancellation_cost_krw'] == 8 and service['cancellation_cost_krw'] == 2
    assert decision['balances'][-1]['available_krw'] == 22 and service['balances'][-1]['available_krw'] == 28


def test_full_refund_follows_changed_hold_and_out_of_window_or_conflicting_terms_fail():
    terms = {'traffic': Terms(2, 10, 10, full_refund=True)}
    costs = {'traffic': 14}
    result = replay(_days(), terms, costs, 30, changes=[Revision('traffic', '2026-03-01', 'service', 6)])
    assert result['rows'][2]['refund_krw'] == 6 and result['cancellation_cost_krw'] == 0
    with pytest.raises(ValueError, match='환급액이 변경한 예약금보다 큽니다'):
        replay(_days(), {'traffic': Terms(2, 10, 10)}, costs, 30,
               changes=[Revision('traffic', '2026-03-01', 'service', 6)])
    with pytest.raises(ValueError, match='2026-03-01 사이'):
        replay(_days(), terms, costs, 30, changes=[Revision('traffic', '2026-03-03', 'decision', 6)])


OPENING = ('충남 당진시 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응. '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '예산 5억원, 최신 관측 유지. 분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준. '
           '차량 운행제한은 이틀 전 관측까지, 도로 살수는 전날 관측까지 써서 비교해줘. '
           '차량 운행제한 이틀 전 확정, 예약금 1천만원, 취소 시 500만원 환급. '
           '도로 살수 전날 확정, 예약금 400만원, 취소 시 200만원 환급. '
           '시행일에 전날 관측 예보로 재확인하고 기준 미달이면 취소.')


def _input():
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    return inputs


def _view(state):
    return resolve(state['result']['document'], state['forecast_context']['replay_choice'])


def _traffic(result):
    return next(row for row in result['methods'][ADVANCE]['rows'] if row['day'] == '2026-01-06' and row['action'] == 'traffic')


def test_direct_and_followup_revision_confirmation_and_csv_preserve_frozen_base(monkeypatch):
    base = respond(None, OPENING, _input(), today='2026-11-09')
    assert _view(base)[0] == 'advance'
    frozen = deepcopy(base['result'])
    direct = respond(None, OPENING + (' 시행일 기준으로 2026년 1월 5일부터 차량 운행제한 예약금을 800만원, '
                                       '취소 시 400만원 환급.'), _input(), today='2026-11-09')
    status, direct_result, _ = _view(direct)
    assert status == 'advance'
    assert set(direct_result['methods']) == {ON_DAY, UNCHANGED, ADVANCE}
    assert (_traffic(direct_result)['hold_krw'], _traffic(direct_result)['refund_krw']) == (8_000_000, 4_000_000)

    def unexpected(*args, **kwargs):
        raise AssertionError('The archived calculation is sufficient for a contract amendment')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, text):
        next_state = respond(state, text, _input(), today='2026-11-09', use_llm=True, config=object())
        assert next_state['result'] == frozen
        return next_state

    pending = ask(base, '1월 5일부터 차량 운행제한 예약금을 800만원으로 낮춰줘')
    status, value, options = _view(pending)
    assert status == 'prompt' and '확정일 기준' in value
    assert options == ('확정일 기준 적용', '시행일 기준 적용')
    decision = ask(pending, '확정일 기준 적용')
    status, value, _ = _view(decision)
    assert status == 'advance'
    assert (_traffic(value)['hold_krw'], _traffic(value)['refund_krw']) == (10_000_000, 5_000_000)
    focused = ask(decision, '2026-01-06 근거 보기')
    status, value, _ = _view(focused)
    assert status == 'advance'
    rows = list(csv.DictReader(StringIO(export(value).decode('utf-8-sig'))))
    proof = next(row for row in rows if row['방식'] == '조건 변경 적용' and row['조치'] == '차량 운행제한')
    assert proof['계약상 예약금(원)'] == '10000000' and not proof['적용한 변경일과 기준']
    restored = ask(focused, CLEAR_CHANGES)
    assert _view(restored)[1] == _view(base)[1]
    goal = ask(decision, '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
    assert '마지막 지급액만' in goal['messages'][-1]['content']
    confirmed = ask(goal, CONFIRM_LAST)
    status, value, _ = _view(confirmed)
    assert status == 'advance' and value['target'] == 5
    assert all(method['intervals'][0][0] == 200_000_000 for method in value['methods'].values())


@pytest.mark.parametrize('text,basis,effective', [
    ('2026-03-01부터 새로 확정하는 도로 살수 환급액 200만원', 'decision', '2026-03-01'),
    ('차량 운행제한은 3월부터 시행일 기준으로 예약금 500만원', 'service', '03-01'),
    ('확정일 기준 3월 3일부터 도로 살수 예약금 300만원', 'decision', '03-03'),
    ('3월 3일부터 도로 살수 예약금 300만원', None, '03-03'),
])
def test_change_header_binds_basis_and_month(text, basis, effective):
    parsed, _ = header(text)
    assert parsed.get('basis') == basis and parsed['effective'] == effective
