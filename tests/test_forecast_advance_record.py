"""Reservation substitutions must reconcile both economic costs and actual cash."""
from copy import deepcopy
import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve as resolve_action
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.reporting.calculation_record import build
from clicomap.reporting.forecast_advance_commitment import ADVANCE, EARLY_PAYMENT, ON_DAY
from clicomap.reporting.forecast_advance_record import select
from clicomap.reporting.forecast_comparison_record import resolve
from portfolio_support import ADVANCE_OPENING, resources


def ask(state, text):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    return respond(state, text, inputs, today='2026-11-18')


@pytest.fixture(scope='module')
def opening():
    return ask(None, ADVANCE_OPENING)


def project(state):
    return resolve(state['result']['document'], state['forecast_context'])


def test_actual_cancellation_cost_is_added_and_original_result_remains_unchanged(opening):
    saved = deepcopy(opening)
    run = project(opening)
    assert run['stats'] == dict(observed_events=25, events_served=12, response_days=23, spent_krw=495_000_000)
    inputs, equations, outputs = build(opening['result'], forecast_run=run)
    assert equations[0].expression == '21일 × 20,000,000원 + 2일 × 8,000,000원 = 436,000,000원'
    assert equations[1].expression == '118,000,000 − 환급 예정 59,000,000 = 59,000,000원'
    assert equations[2].expression == '436,000,000 + 59,000,000 = 495,000,000원'
    assert any(row.expression == '495,000,000원' for row in outputs)
    assert all('496,000,000' not in row.expression for column in (inputs, equations, outputs) for row in column)
    assert run['daily'][-1]['remaining_krw'] == run['daily'][-1]['available_krw'] == 5_000_000
    assert opening == saved


def test_delayed_refunds_are_never_counted_as_available_cash_and_day_scope_keeps_the_right_cost(opening):
    delayed = ask(opening, '환급은 취소 후 3일 뒤')
    run = project(delayed)
    assert any(row['pending_refund_krw'] > 0 for row in run['daily'])
    for row in run['daily']:
        assert row['released_krw'] == sum(row[key] for key in ('available_krw', 'held_krw', 'pending_refund_krw', 'spent_krw'))
    focused = ask(delayed, '2026-01-06 근거 보기')
    day = project(focused)
    assert {row['day'] for row in day['service_rows']} == {'2026-01-06'}
    assert day['stats']['spent_krw'] == 5_000_000
    columns = build(focused['result'], forecast_run=day)
    assert columns[0][0].expression == '충남 당진시 · 2026-01-06'
    assert columns[1][2].expression == '0 + 5,000,000 = 5,000,000원'
    assert columns[2][-1].label == '기간말 전체 가용 현금'
    assert columns[2][4].expression == '5,000,000원 / 0원'
    ledger = next(row for row in run['daily'] if row['date']=='2026-01-06')
    assert ledger['pending_refund_krw'] > 0
    assert columns[2][-2].expression == (f"가용 {ledger['available_krw']:,}원 · 예약 중 {ledger['held_krw']:,}원 · "
                                         f"환급 대기 {ledger['pending_refund_krw']:,}원")
    amounts = [ledger[key] for key in ('released_krw','spent_krw','held_krw','pending_refund_krw')]
    assert columns[1][-1].expression == ' − '.join(f'{amount:,}' for amount in amounts)+f" = {ledger['available_krw']:,}원"
    answer = focused['messages'][-1]['content']
    assert '2026-01-06의 확정·시행 내역' in answer
    assert '환급 예정액은 5,000,000원' in answer and '입금 예정일은 2026-01-09' in answer


def test_payment_method_selection_uses_the_moved_schedule_and_preserves_original_amount(opening):
    state = ask(ask(opening, '환급은 취소 후 3일 뒤'), '3월 1일 공통 지급을 2월 20일로 앞당겨줘')
    run = project(state)
    assert run['advance_method'] == EARLY_PAYMENT
    assert run['request']['releases'][-1] == dict(date='2026-02-20', account='shared', amount_krw=300_000_000)
    original = select(state['result']['document'], run, ADVANCE)
    assert original['request']['releases'][-1]['date'] == '2026-03-01'
    assert select(state['result']['document'], original, EARLY_PAYMENT)['daily'] == run['daily']
    assert state['result'] == opening['result']


def test_minimum_budget_replays_exactly_the_selected_methods_feasible_amount(opening):
    pending = ask(opening, '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
    assert 'prompt' in project(pending)
    state = ask(pending, CONFIRM_LAST)
    _, report, _ = resolve_action(state['result']['document'], state['forecast_context']['replay_choice'])
    run = project(state)
    expected = report['methods'][ADVANCE]['intervals'][0][0]
    assert run['request']['budget_krw'] == expected
    assert run['stats']['events_served'] >= 5
    assert run['stats']['response_days'] - run['stats']['events_served'] <= 12
    assert run['daily'][-1]['remaining_krw'] == expected-run['stats']['spent_krw']
    assert next((row['amount_krw'] for row in run['request']['releases'] if row['date'] == '2026-03-01'), 0) == expected-200_000_000
    assert str(expected) != str(report['cap'])


def test_implementation_switches_the_first_record_math_sources_and_graph_together(opening):
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state.saved)', default_timeout=60)
    app.session_state['saved'] = opening
    app.run()
    assert not app.exception
    first = next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert '495,000,000원' in first and '예약 10,000,000원' in first
    assert '496,000,000' not in first
    next(button for button in app.button if button.label=='모형 설명 열기').click().run()
    assert not app.exception
    assert any('def _settle' in node.value for node in app.code)
    chart = next(item for item in app.get('plotly_chart') if item.key == 'cw_model_replay_budget')
    spec = json.loads(chart.proto.spec)
    assert spec['data'][0]['y'][-1] == 5 and any(row['name'] == '예약 중' for row in spec['data'])
    selector = next(box for box in app.selectbox if box.label == '예약·환급 비교 방식')
    selector.set_value(ON_DAY).run()
    assert not app.exception
    updated = next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert '492,000,000원' in updated and '예약 0원' in updated
    assert '495,000,000원' not in updated
    chart = next(item for item in app.get('plotly_chart') if item.key == 'cw_model_replay_budget')
    assert json.loads(chart.proto.spec)['data'][0]['y'][-1] == 8


def test_pause_before_and_after_have_exact_operating_constraints_and_cash(opening):
    delayed = ask(opening, '환급은 취소 후 3일 뒤')
    paused = ask(delayed, '도로 살수는 4월 1일부터 30일까지 쉬는 조건으로 비교해줘')
    run = project(paused)
    assert run['advance_method'] == '중단 변경 후' and run['stats']['spent_krw'] == 493_000_000
    assert run['request']['availability']['water']['closed_windows'] == [['2026-04-01', '2026-04-30']]
    prior = select(paused['result']['document'], run, '중단 변경 전')
    assert prior['stats']['spent_krw'] == 496_000_000
    assert prior['request']['availability']['water'] == {'weekdays': [5, 6]}
    assert not any('04-01~' in row.expression for row in prior['columns'][0])
    for trial in (run, prior):
        assert sum(row['spent_krw'] for row in trial['service_rows']) == trial['stats']['spent_krw']
        assert trial['daily'][-1]['remaining_krw'] == 500_000_000-trial['stats']['spent_krw']


def test_notice_variants_use_complete_real_runs_including_unchanged_rows(opening):
    state = ask(ask(opening, '환급은 취소 후 3일 뒤'),
                '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
    run = project(state)
    assert run['advance_method'] == '지정일 공지'
    report = run['advance_source']['report']['notice_review']
    for method, exact in report['runs'].items():
        trial = select(state['result']['document'], run, method)
        assert trial['stats']['spent_krw'] == exact['spent_krw']
        assert trial['stats']['events_served'] == exact['high']
        assert trial['service_rows'] == exact['rows']
        assert trial['daily'][-1]['available_krw'] == exact['balances'][-1]['available_krw']
    applied = ' '.join(row.expression for row in run['columns'][0])
    assert '2026-04-04 공지' in applied and '토·일요일' in applied and '최신 관측 유지' in applied
