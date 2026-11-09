from datetime import date, timedelta
from copy import deepcopy
from io import StringIO
import csv

import pytest

from clicomap.planning.forecast_advance_commitment import Service, Terms, replay
from clicomap.reporting.forecast_advance_commitment import ADVANCE, ON_DAY, _goal_profile


def case(days, actions, *, alarm=(), cancelled=(), lead=2):
    return [Service(day, action, day.endswith('02'), (day, action) in alarm, True,
                    (date.fromisoformat(day) - timedelta(days=lead)).isoformat(), (day, action) in cancelled)
            for day in days for action in actions]


def release(day, amount, account='shared'):
    return dict(date=day, amount_krw=amount, account=account)


def test_refund_returns_to_original_accounts_before_other_same_day_decisions():
    days = ['2026-01-01', '2026-01-02', '2026-01-03', '2026-01-04']
    costs = {'traffic': 13, 'water': 4}
    term = {'traffic': Terms(2, 10, 5), 'water': Terms(0, 0, 0)}
    services = case(days, costs, alarm={(days[2], 'traffic'), (days[2], 'water')},
                    cancelled={(days[2], 'traffic')})
    sources = dict(reserves_krw={'traffic': 3}, top_up='shared')
    paid = [release(days[0], 7), release(days[0], 3, 'traffic')]
    result = replay(services, term, costs, 10, funding=sources, releases=paid, exclusive=True)
    a, b = [row for row in result['rows'] if row['day'] == days[2]]
    assert (a['status'], a['decision_day'], a['hold_krw'], a['refund_krw'], a['spent_krw']) == ('cancelled', days[0], 10, 5, 5)
    assert (b['status'], b['service_available_krw']) == ('responded', 4)
    assert result['spending_by_account'] == {'shared': 7, 'traffic': 2}
    assert result['cancellation_cost_krw'] == 5 and result['spent_krw'] == 9
    assert result['balances'][-1]['available_krw'] == 1
    assert all(row['released_krw'] == row['held_krw'] + row['available_krw'] + row['spent_krw']
               for row in result['balances'])


def test_same_service_priority_cannot_replace_an_earlier_commitment_and_delayed_cash_is_visible():
    days = ['2026-01-01', '2026-01-02', '2026-01-03', '2026-01-04']
    costs = {'traffic': 8, 'water': 4}
    term = {'traffic': Terms(1, 4, 2), 'water': Terms(2, 2, 1)}
    services = case(days, costs, alarm={(days[2], 'traffic'), (days[2], 'water'), (days[0], 'water')})
    paid = [release(days[0], 2), release(days[2], 8)]
    result = replay(services, term, costs, 10, releases=paid, exclusive=True)
    first_water = next(row for row in result['rows'] if row['action'] == 'water')
    assert first_water['status'] == 'decision_release' and first_water['decision_day'] == '2025-12-30'
    statuses = [row['status'] for row in result['rows'] if row['day'] == days[2]]
    assert statuses == ['priority', 'responded']


def test_holds_refund_and_service_shortage_match_exhaustive_won_domain():
    days = ['2026-01-01', '2026-01-02', '2026-01-03', '2026-01-04']
    costs = {'traffic': 7, 'water': 5}
    term = {'traffic': Terms(1, 3, 1), 'water': Terms(2, 4, 4)}
    services = case(days, costs, alarm={(days[1], 'traffic'), (days[2], 'water'), (days[3], 'traffic')},
                    cancelled={(days[2], 'water')})
    final = days[2]

    def evaluate(amount, flexible=None):
        paid = [release(days[0], 6)] + ([release(final, amount - 6)] if amount > 6 else [])
        return replay(services, term, costs, amount, releases=paid, flexible_after=flexible)

    direct = {amount: evaluate(amount) for amount in range(6, 26)}
    for target, maximum in ((1, None), (1, 0), (0, 1)):
        spans = _goal_profile(evaluate, 6, 25, target, maximum, final)
        assert {amount for start, end in spans for amount in range(start, end + 1)} == {
            amount for amount, row in direct.items()
            if row['high'] >= target and (maximum is None or row['ordinary'] <= maximum)}
    assert any(row['status'] == 'service_release' for row in direct[10]['rows'])


def test_later_observation_and_unconfirmed_terms_are_rejected():
    day = '2026-01-03'
    with pytest.raises(ValueError, match='늦은 관측'):
        replay([Service(day, 'traffic', True, True, True, '2026-01-02')],
               {'traffic': Terms(2, 1, 0)}, {'traffic': 2}, 3)
    with pytest.raises(ValueError, match='환급액'):
        replay([Service(day, 'traffic', True, True, True, '2026-01-01')],
               {'traffic': Terms(2, 1, 2)}, {'traffic': 2}, 3)


def test_archived_chat_requires_terms_and_recheck_and_keeps_original_snapshot(monkeypatch):
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.forecast_action_rule_question import resolve
    from clicomap.assistant.forecast_advance_input import OPEN, RECHECK
    from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
    from clicomap.dashboard.forecast_advance_view import export
    from portfolio_support import resources

    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    state = respond(None, (
        '충남 당진시 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응. '
        '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
        '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
        '예산 5억원, 최신 관측 유지. 분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준. '
        '차량 운행제한은 이틀 전 관측까지, 도로 살수는 전날 관측까지 써서 비교해줘.'
    ), inputs, today='2026-11-09')
    assert state['result'], state['clarification']
    assert '같은 예산' in state['messages'][-1]['content']
    frozen = deepcopy(state['result'])

    def unavailable(*args, **kwargs):
        raise AssertionError('Advance comparisons use the saved forecast values')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unavailable)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unavailable)

    def ask(text):
        nonlocal state
        state = respond(state, text, inputs, today='2026-11-09', use_llm=True, config=object())
        assert state['result'] == frozen
        return state['messages'][-1]['content']

    def view():
        return resolve(frozen['document'], state['forecast_context']['replay_choice'])

    assert '예약금' in ask(OPEN)
    assert '도로 살수' in ask('차량 운행제한 이틀 전 확정, 예약금 1천만원, 취소 시 500만원 환급')
    assert '재확인' in ask('도로 살수 전날 확정, 예약금 400만원, 취소 시 200만원 환급')
    assert '59,000,000원' in ask(RECHECK)
    status, result, _ = view()
    assert status == 'advance'
    assert tuple(result['methods'][ON_DAY][key] for key in ('high', 'ordinary', 'spent_krw')) == (13, 14, 492_000_000)
    scenario = result['methods'][ADVANCE]
    assert tuple(scenario[key] for key in ('high', 'ordinary', 'spent_krw', 'refunded_krw', 'cancellation_cost_krw')) == (
        12, 11, 495_000_000, 59_000_000, 59_000_000)
    sample = next(row for row in scenario['rows'] if row['status'] == 'cancelled' and row['refund_krw'])
    assert sample['decision_day'] < sample['day']
    assert sample['decision_day'] in ask(f'{sample["day"]} 근거 보기')
    _, focused, _ = view()
    records = list(csv.DictReader(StringIO(export(focused).decode('utf-8-sig'))))
    assert len(records) == 4 and {row['시행일'] for row in records} == {sample['day']}
    assert '마지막 지급액만' in ask('고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
    assert '최소 예산' in ask(CONFIRM_LAST)
    assert view()[1]['target'] == 5
