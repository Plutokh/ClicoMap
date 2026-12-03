"""The first record must follow the actual notice candidate, forecast and budget."""
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve as resolve_action
from clicomap.reporting.forecast_comparison_record import resolve
from clicomap.reporting.forecast_advance_scenarios import select
from clicomap.reporting.forecast_notice_review import DATED
from portfolio_support import ADVANCE_OPENING, resources


NOTICE = ('차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, '
          '도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?')
CANDIDATES = ('공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. '
              '고농도 최소 12일, 평상시 최대 11일, 취소 비용 최소')


def ask(state, text):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    return respond(state, text, inputs, today='2026-11-18')


def project(state, **selection):
    return resolve(state['result']['document'], state['forecast_context'], selection=selection)


def actual(state):
    status, value, _ = resolve_action(state['result']['document'], state['forecast_context']['replay_choice'])
    assert status == 'advance'
    return value


@pytest.fixture(scope='module')
def searched():
    state = None
    for text in (ADVANCE_OPENING+' 환급은 취소 후 3일 뒤.', NOTICE, CANDIDATES):
        state = ask(state, text)
    return state


@pytest.fixture(scope='module')
def multiple(searched):
    state = ask(searched, '공지 후보에서 고농도 최소 9일, 평상시 최대 20일')
    return ask(state, '같은 후보 예보별 비교')


@pytest.fixture(scope='module')
def funded(multiple):
    return ask(multiple, '예산을 8억원까지 늘리면 목표를 맞출 수 있어?')


def test_recommended_candidate_uses_the_recommended_dates_and_notice_cancellation_cost(searched):
    before = deepcopy(searched)
    run = project(searched)
    assert run['scenario_selection']['case'] == 1
    assert tuple(item.announced for item in run['advance_source']['report']['notice_review']['notices']) == (
        '2026-03-28', '2026-04-02')
    assert run['stats']['spent_krw'] == 493_000_000
    assert run['columns'][1][-1].expression == '0 − 0 = 0원'
    assert run['columns'][2][4].expression == '57,000,000원 / 0원'
    other = select(searched['result']['document'], run, case=12)
    assert other['scenario_selection']['case'] == 12
    assert other['columns'][1][-1].analysis_value == '7,000,000 원'
    assert searched == before


def test_each_forecast_matches_its_actual_case_while_the_joint_envelope_is_distinct(multiple):
    report = actual(multiple)
    case = report['notice_search']['rows'][0]
    first = project(multiple)
    assert first['scenario_selection']['model'] == 'timestral_pm'
    for model, expected in case['by_model'].items():
        run = select(multiple['result']['document'], first, model=model)
        assert run['stats']['spent_krw'] == expected['spent_krw']
        assert run['stats']['events_served'] == expected['high']
        assert run['stats']['response_days'] == expected['high']+expected['ordinary']
        assert set(run['advance_source']['base']['action_models'].values()) == {model}
        assert run['daily'][-1]['remaining_krw'] == 500_000_000-expected['spent_krw']
        assert '4개 예보 비교표' in run['columns'][2][-1].label
        assert f'{case["spent_krw"]:,}원' in run['columns'][2][-1].expression


def test_common_minimum_uses_552_million_and_preserves_the_fixed_first_payment(funded):
    frozen = deepcopy(funded['result'])
    run = project(funded)
    assert run['request']['budget_krw'] == 552_000_000
    assert run['request']['releases'] == [dict(date='2026-01-01', account='shared', amount_krw=200_000_000),
                                          dict(date='2026-03-01', account='shared', amount_krw=352_000_000)]
    assert run['columns'][2][0].expression == '552,000,000원'
    assert run['columns'][2][-1].expression.endswith('모두 목표 충족')
    for model in run['scenario_controls']['model']:
        row = select(funded['result']['document'], run, model=model)
        assert row['stats']['events_served'] >= 9
        assert row['stats']['response_days']-row['stats']['events_served'] <= 20
        assert row['stats']['spent_krw'] == sum(item['spent_krw'] for item in row['service_rows'])
    assert funded['result'] == frozen


def test_one_won_boundary_recalculates_the_limiting_forecast_and_shared_goal(funded):
    state = ask(funded, '왜 이 금액부터 목표를 맞춰?')
    run = project(state)
    assert run['request']['budget_krw'] == 552_000_000
    assert run['scenario_selection']['model'] == 'ridge_pm'
    assert run['scenario_selection']['edge_side'] == 'after'
    before = select(state['result']['document'], run, edge_side='before')
    assert before['request']['budget_krw'] == 551_999_999
    assert before['stats']['events_served'] == 8 and run['stats']['events_served'] == 9
    assert before['columns'][2][-1].expression.endswith('공통 목표 미충족')
    assert run['columns'][2][-1].expression.endswith('모두 목표 충족')
    assert before['daily'] != run['daily'] and state['result'] == funded['result']


def test_model_comparison_can_trace_each_forecasts_own_reservation_ledger(searched):
    state = ask(ask(None, ADVANCE_OPENING+' 환급은 취소 후 3일 뒤.'), '같은 지급 일정에서 예보별 결과를 비교해줘')
    run = project(state)
    report = actual(state)['model_review']
    for row in report['rows']:
        selected = select(state['result']['document'], run, model=row['model'])
        assert selected['stats']['spent_krw'] == row['after']['spent_krw']
        assert selected['stats']['events_served'] == row['after']['high']
        assert row['label'] in selected['label']


def test_analysis_and_implementation_keep_the_same_selected_candidate(searched):
    app = AppTest.from_string('import streamlit as st\n'
        'from clicomap.dashboard.model_implementation import render as implementation\n'
        'from clicomap.dashboard.forecast_action_rule_view import render as analysis\n'
        'saved=st.session_state.saved\n'
        'screen=st.segmented_control("screen", ["analysis","implementation"], default="analysis")\n'
        'if screen=="analysis":\n'
        ' analysis(saved["result"]["document"],saved["forecast_context"]["replay_choice"],saved["result"]["seal"],"당진시")\n'
        'else: implementation(saved)', default_timeout=60)
    app.session_state['saved'] = searched
    app.run()
    assert not app.exception
    next(box for box in app.selectbox if box.label == '확인할 공지일 조합').set_value(11).run()
    app.segmented_control[0].set_value('implementation').run()
    assert not app.exception
    control = next(box for box in app.selectbox if box.label == '계산 기록의 공지일 후보')
    assert control.value == 12
    summary = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert '공지 후보 12' in summary and '공지로 인한 취소' in summary
    control.set_value(1).run()
    app.segmented_control[0].set_value('analysis').run()
    assert not app.exception
    assert next(box for box in app.selectbox if box.label == '확인할 공지일 조합').value == 0


def test_unattainable_goal_is_distinct_from_missing_data_and_uses_the_actual_upper_budget(multiple):
    state = ask(ask(multiple, '공지 후보에서 고농도 최소 26일로 바꿔줘'),
                '예산을 8억원까지 늘리면 목표를 맞출 수 있어?')
    run = project(state)
    assert 'prompt' not in run and run['request']['budget_krw'] == 800_000_000
    assert run['columns'][2][0].label == '충족 구간 없음 · 재계산한 상한'
    assert run['columns'][2][-1].expression.endswith('공통 목표 미충족')
    assert all('최소예산' not in row.label for row in run['columns'][2])


def test_opening_implementation_and_switching_forecasts_reuses_the_expensive_budget_report(funded, monkeypatch):
    from unittest.mock import Mock
    from clicomap.dashboard import forecast_action_rule_view as view

    calls = Mock(wraps=view.intake.resolve)
    monkeypatch.setattr(view.intake, 'resolve', calls)
    app = AppTest.from_string('import streamlit as st\n'
        'from clicomap.dashboard.model_implementation import render as implementation\n'
        'from clicomap.dashboard.forecast_action_rule_view import render as analysis\n'
        'saved=st.session_state.saved\n'
        'screen=st.segmented_control("screen", ["analysis","implementation"], default="analysis")\n'
        'if screen=="analysis":\n'
        ' analysis(saved["result"]["document"],saved["forecast_context"]["replay_choice"],saved["result"]["seal"],"당진시")\n'
        'else: implementation(saved)', default_timeout=60)
    app.session_state['saved'] = funded
    app.session_state['cw_thread_id'] = 'cache-proof'
    app.run()
    assert not app.exception and calls.call_count == 1
    app.segmented_control[0].set_value('implementation').run()
    assert not app.exception and calls.call_count == 1
    next(box for box in app.selectbox if box.label == '계산 기록의 예보').set_value('ridge_pm').run()
    assert not app.exception and calls.call_count == 1
    summary = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert '552,000,000원' in summary


def test_common_minimum_comes_from_the_resolved_analysis(funded):
    state = deepcopy(funded)
    analysis = resolve(state['result']['document'], state['forecast_context'])
    metric = next(row for row in analysis['metrics'] if row['label'] == '이 후보의 공통 충족 최소예산')
    assert metric['value'] == 552_000_000
