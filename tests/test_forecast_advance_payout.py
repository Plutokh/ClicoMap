import csv
from copy import deepcopy
from io import StringIO

import pytest

from clicomap.assistant import forecast_advance_payout_input as intake
from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.dashboard.forecast_advance_view import export
from clicomap.planning.forecast_advance_commitment import Revision, Service, Terms
from clicomap.reporting import forecast_advance_commitment as reporting
from portfolio_support import resources


def _payout(day, amount, account='shared'):
    return dict(date=f'2026-03-{day:02}', amount_krw=amount, account=account)


@pytest.mark.parametrize('command', [
    '3월 4일 공통 지급을 3월 2일로 앞당겨줘',
    '마지막 공통 지급일을 2026-03-02로 앞당겨서 비교해줘.',
    '같은 예산에서 2026년 3월 4일의 공통 재원 지급을 3월 2일로 앞당기면 어떨까?',
])
def test_grounded_payment_command(command):
    query, error = intake.requested(command)
    assert error is None
    assert intake.resolve(query, [_payout(1, 6), _payout(4, 2)], '2026-03-01', '2026-04-30') == (
        dict(source='2026-03-04', target='2026-03-02', account='shared'), None)


def test_reconfirm_two_payments_and_keep_dedicated_account():
    releases = [_payout(1, 6), _payout(4, 2), _payout(4, 5, 'traffic')]
    query, _ = intake.requested('3월 4일 지급을 3월 1일로 앞당겨줘')
    move, issue = intake.resolve(query, releases, '2026-03-01', '2026-04-30')
    assert move is None and tuple(intake.OPTIONS[x] for x in issue[1]) == ('shared', 'traffic')
    moved, _ = intake.resolve(dict(query, account='traffic'), releases, '2026-03-01', '2026-04-30')
    assert reporting.move_installment(releases, moved) == [_payout(1, 6), _payout(1, 5, 'traffic'), _payout(4, 2)]
    shared, _ = intake.resolve(dict(query, account='shared'), releases, '2026-03-01', '2026-04-30')
    assert reporting.move_installment(releases, shared) == [_payout(1, 8), _payout(4, 5, 'traffic')]
    for invalid in ('2월 30일', '3월 5일', '2025-03-01'):
        assert intake.resolve(dict(query, target=invalid), releases, '2026-03-01', '2026-04-30')[0] is None
    assert intake.requested('3월 4일 지급을 3월 1일로 앞당기지 마')[0] is None
    assert releases == [_payout(1, 6), _payout(4, 2), _payout(4, 5, 'traffic')]


def test_neither_change_alone_closes_cash_gap_and_minimum_tracks_new_payment_day(monkeypatch):
    services = [Service(f'2026-03-{day:02}', key, day == 2, day == 2, True, f'2026-03-0{day-1}' if day > 1 else '2026-02-28',
                        day == 2 and key == 'traffic') for day in range(1, 5) for key in ('traffic', 'water')]
    monkeypatch.setattr(reporting, '_services', lambda *args, **kwargs: services)
    request = dict(budget_krw=8, allocation='joint', actions=[dict(action='traffic', daily_cost_krw=10),
                   dict(action='water', daily_cost_krw=7)], releases=[_payout(1, 6), _payout(4, 2)])
    terms = dict(traffic=Terms(1, 6, 5, refund_delay_days=1), water=Terms(0, 0, 0))
    move = dict(source='2026-03-04', target='2026-03-02', account='shared')
    value = reporting.compare({}, {'budget_request': request}, terms, recheck=True, payout_move=move, target=1)
    methods = value['methods']
    assert [(row['high'], row['intervals']) for row in methods.values()] == [(0, []), (0, []), (0, []), (1, [(8, 8)])]
    assert [next(row['service_available_krw'] for row in method['rows'] if row['day'] == '2026-03-02'
                 and row['action'] == 'water') for method in methods.values()] == [0, 2, 5, 7]
    assert all(method['balances'][-1]['released_krw'] == 8 for method in methods.values())
    floor = reporting.compare({}, {'budget_request': request}, terms, recheck=True, payout_move=move, amount=6)
    assert floor['payout_move']['amount_krw'] == 0 and not any(method['high'] for method in floor['methods'].values())
    previous = reporting.compare({}, {'budget_request': request}, terms, recheck=True)
    changed = reporting.compare({}, {'budget_request': request}, terms, recheck=True,
                                changes=[Revision('traffic', '2026-03-02', 'service', 6, 'full')])
    assert changed['methods'][reporting.UNCHANGED] == previous['methods'][reporting.ADVANCE]
    assert changed['methods'][reporting.UNCHANGED]['high'] == 0


def test_conversation_moves_frozen_payment_and_keeps_refund_and_csv(monkeypatch):
    from test_forecast_advance_refund_timing import OPENING

    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    base = respond(None, OPENING + ' 환급은 취소 후 3일 뒤.', inputs, today='2026-11-09')
    frozen = deepcopy(base['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Use the saved calculation and no provider for the follow-up')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, text):
        result = respond(state, text, inputs, today='2026-11-09', use_llm=True, config=object())
        assert result['result'] == frozen
        return result

    def view(state):
        return resolve(state['result']['document'], state['forecast_context']['replay_choice'])

    moved = ask(base, '3월 1일 공통 지급을 2월 20일로 앞당겨줘')
    status, result, _ = view(moved)
    assert status == 'advance' and result['payout_move'] == dict(source='2026-03-01', target='2026-02-20',
                                                               account='shared', amount_krw=300_000_000)
    assert result['refund_delays'] == {'traffic': 3, 'water': 3}
    for method in (reporting.ADVANCE, reporting.IMMEDIATE_REFUND):
        assert result['methods'][method] == view(base)[1]['methods'][method]
    assert view(ask(moved, '지급일 변경 취소'))[1] == view(base)[1]
    invalid = ask(moved, '3월 1일 공통 지급을 3월 2일로 앞당겨줘')
    assert view(invalid)[0] == 'prompt' and '앞선 날짜' in view(invalid)[1]
    detail = ask(moved, '2026-02-22 근거 보기')
    rows = list(csv.DictReader(StringIO(export(view(detail)[1]).decode('utf-8-sig'))))
    assert len(rows) == 8 and {row['시행일'] for row in rows} == {'2026-02-22'}
    assert [(row['기존 지급일'], row['새 지급일'], row['앞당긴 지급액(원)']) for row in rows if row['새 지급일']] == [
        ('2026-03-01', '2026-02-20', '300000000')] * 4
