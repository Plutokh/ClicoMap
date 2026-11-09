import csv
from copy import deepcopy
from io import StringIO
import json

import pytest

from clicomap.assistant import forecast_advance_payout_input as intake
from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.dashboard.forecast_advance_view import export
from clicomap.planning.forecast_advance_commitment import Revision, Service, Terms
from clicomap.reporting import forecast_advance_commitment as reporting
from portfolio_support import ADVANCE_OPENING, resources


def _payout(day, amount, account='shared'):
    return dict(date=f'2026-03-{day:02}', amount_krw=amount, account=account)


@pytest.mark.parametrize('command', [
    '3월 4일 공통 지급을 3월 2일로 앞당겨줘',
    '마지막 공통 지급일을 2026-03-02로 앞당겨서 비교해줘.',
    '같은 예산에서 2026년 3월 4일의 공통 재원 지급을 3월 2일로 앞당기면 어떨까?',
])
def test_grounded_payment_command(command):
    queries, error = intake.requested(command)
    assert error is None
    assert intake.resolve(queries, [_payout(1, 6), _payout(4, 2)], '2026-03-01', '2026-04-30') == (
        [dict(source='2026-03-04', target='2026-03-02', account='shared')], None)


def test_reconfirm_two_payments_and_keep_dedicated_account():
    releases = [_payout(1, 6), _payout(4, 2), _payout(4, 5, 'traffic')]
    (query,), _ = intake.requested('3월 4일 지급을 3월 1일로 앞당겨줘')
    move, issue = intake.resolve([query], releases, '2026-03-01', '2026-04-30')
    assert move is None and tuple(intake.OPTIONS[x] for x in issue[1]) == ('shared', 'traffic')
    moved, _ = intake.resolve([dict(query, account='traffic')], releases, '2026-03-01', '2026-04-30')
    assert reporting.move_installments(releases, moved) == [_payout(1, 6), _payout(1, 5, 'traffic'), _payout(4, 2)]
    shared, _ = intake.resolve([dict(query, account='shared')], releases, '2026-03-01', '2026-04-30')
    assert reporting.move_installments(releases, shared) == [_payout(1, 8), _payout(4, 5, 'traffic')]
    for invalid in ('2월 30일', '3월 5일', '2025-03-01'):
        assert intake.resolve([dict(query, target=invalid)], releases, '2026-03-01', '2026-04-30')[0] is None
    assert intake.requested('3월 4일 지급을 3월 1일로 앞당기지 마')[0] is None
    assert releases == [_payout(1, 6), _payout(4, 2), _payout(4, 5, 'traffic')]


def test_simultaneous_swap_is_order_independent_and_moves_original_amounts():
    releases = [_payout(1, 6), _payout(4, 2), _payout(4, 5, 'traffic')]
    question = '3월 4일 공통 지급을 3월 1일로 앞당기고, 3월 1일 공통 지급을 3월 4일로 미뤄줘'
    queries, issue = intake.requested(question)
    assert issue is None
    moves, issue = intake.resolve(queries, releases, '2026-03-01', '2026-04-30')
    assert issue is None
    assert reporting.move_installments(releases, moves) == reporting.move_installments(releases, reversed(moves)) == [
        _payout(1, 2), _payout(4, 6), _payout(4, 5, 'traffic')]
    invalid, issue = intake.resolve([queries[0], queries[0]], releases, '2026-03-01', '2026-04-30')
    assert invalid is None and '두 번' in issue[0]
    assert intake.requested(question + ', 금액은 알아서')[0] is None
    assert intake.requested('환급 지급일을 3일 뒤로 변경해줘') is None
    assert intake.requested('예약금만 바꿔줘. 지급일은 그대로 둬.') is None


def test_ambiguous_second_payment_keeps_first_and_provides_exact_csv(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    schedule = ('총예산 5억원 중 도로 살수 전용 재원 8천만원. 부족하면 공통 예산으로 보태줘. '
                '분할 지급: 2026-01-01 공통 2억원, 2026-03-01 공통 2억2000만원, '
                '2026-03-01 도로 살수 전용 재원 8천만원.')
    opening = (ADVANCE_OPENING.replace('예산 5억원, ', '')
               .replace('분할 지급: 2026-01-01 2억원, 2026-03-01 3억원.', schedule))
    base = respond(None, opening + ' 환급은 취소 후 3일 뒤.', inputs, today='2026-11-09')
    assert base['result'], base.get('clarification')
    frozen = deepcopy(base['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Payout edits must not rerun a forecast or call a provider')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)

    def ask(state, question):
        answer = respond(state, question, inputs, today='2026-11-09', use_llm=True, config=object())
        assert answer['result'] == frozen
        return answer, resolve(answer['result']['document'], answer['forecast_context']['replay_choice'])

    pending, (status, question, options) = ask(base, '1월 1일 공통 지급을 1월 5일로 미루고, 3월 1일 지급을 2월 20일로 앞당겨줘')
    assert status == 'prompt' and '2번' in question
    assert '지급 변경 2번 · 도로 살수 전용 재원 지급 적용' in options
    moved, (status, result, _) = ask(pending, '지급 변경 2번 · 도로 살수 전용 재원 지급 적용')
    assert status == 'advance'
    assert result['payout_moves'] == [dict(source='2026-01-01', target='2026-01-05', account='shared', amount_krw=200_000_000),
                                     dict(source='2026-03-01', target='2026-02-20', account='water', amount_krw=80_000_000)]
    assert result['methods'][reporting.ADVANCE]['balances'][-1]['released_krw'] == 500_000_000
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.forecast_advance_view import render\n'
                              'render(st.session_state["value"], "test")', default_timeout=60)
    app.session_state['value'] = result
    app.run()
    assert not app.exception
    assert any(button.label == 'CSV 저장' for button in app.get('download_button'))
    _, (_, detail, _) = ask(moved, '2026-02-24 근거 보기')
    rows = list(csv.DictReader(StringIO(export(detail).decode('utf-8-sig'))))
    assert {row['방식'] for row in rows if row['지급 변경 목록(JSON)']} == {'지급일만 변경', '지급일 변경 + 당일 환급'}
    assert all(json.loads(row['지급 변경 목록(JSON)']) == result['payout_moves'] for row in rows if row['지급 변경 목록(JSON)'])


def test_neither_change_alone_closes_cash_gap_and_minimum_tracks_new_payment_day(monkeypatch):
    services = [Service(f'2026-03-{day:02}', key, day == 2, day == 2, True, f'2026-03-0{day-1}' if day > 1 else '2026-02-28',
                        day == 2 and key == 'traffic') for day in range(1, 5) for key in ('traffic', 'water')]
    monkeypatch.setattr(reporting, '_services', lambda *args, **kwargs: services)
    request = dict(budget_krw=8, allocation='joint', actions=[dict(action='traffic', daily_cost_krw=10),
                   dict(action='water', daily_cost_krw=7)], releases=[_payout(1, 6), _payout(4, 2)])
    terms = dict(traffic=Terms(1, 6, 5, refund_delay_days=1), water=Terms(0, 0, 0))
    move = dict(source='2026-03-04', target='2026-03-02', account='shared')
    value = reporting.compare({}, {'budget_request': request}, terms, recheck=True, payout_moves=[move], target=1)
    methods = value['methods']
    assert [(row['high'], row['intervals']) for row in methods.values()] == [(0, []), (0, []), (0, []), (1, [(8, 8)])]
    assert [next(row['service_available_krw'] for row in method['rows'] if row['day'] == '2026-03-02'
                 and row['action'] == 'water') for method in methods.values()] == [0, 2, 5, 7]
    assert all(method['balances'][-1]['released_krw'] == 8 for method in methods.values())
    floor = reporting.compare({}, {'budget_request': request}, terms, recheck=True, payout_moves=[move], amount=6)
    assert floor['payout_moves'][0]['amount_krw'] == 0 and not any(method['high'] for method in floor['methods'].values())
    previous = reporting.compare({}, {'budget_request': request}, terms, recheck=True)
    changed = reporting.compare({}, {'budget_request': request}, terms, recheck=True,
                                changes=[Revision('traffic', '2026-03-02', 'service', 6, 'full')])
    assert changed['methods'][reporting.UNCHANGED] == previous['methods'][reporting.ADVANCE]
    assert changed['methods'][reporting.UNCHANGED]['high'] == 0


def test_conversation_moves_frozen_payment_and_keeps_refund_and_csv(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    base = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', inputs, today='2026-11-09')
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
    assert status == 'advance' and result['payout_moves'][0] == dict(source='2026-03-01', target='2026-02-20',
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
