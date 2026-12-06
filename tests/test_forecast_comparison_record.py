"""A follow-up comparison must never display the earlier plan's substitutions."""
from copy import deepcopy

import json
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import DATES
from clicomap.assistant.forecast_vote_question import resolve as resolve_vote
from clicomap.reporting.calculation_record import build
from clicomap.reporting.forecast_comparison_record import resolve, scenario
from portfolio_support import resources


OPENING = ('충남 당진시에서 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 일정을 비교해줘. '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
           '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준.')


def ask(state, text):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    return respond(state, text, inputs, today='2026-11-18')


@pytest.fixture(scope='module')
def opening():
    state = ask(None, OPENING)
    assert state['result'], state['clarification']
    return state


def test_action_rule_followup_uses_the_active_comparison_for_numbers_and_budget_graph(opening):
    saved = deepcopy(opening)
    state = ask(ask(opening, '차량 운행제한은 점예측, 도로 살수는 예측 상한으로 바꾸면 어때?'), '예보는 Timestral로')
    run = resolve(state['result']['document'], state['forecast_context'])
    assert run['stats']['spent_krw'] == 176_000_000 and run['stats']['events_served'] == 8
    columns = build(state['result'], forecast_run=run)
    assert columns[1][1].expression == '6일 × 20,000,000원 + 7일 × 8,000,000원 = 176,000,000원'
    assert all('496,000,000' not in item.expression for column in columns for item in column)
    assert opening == saved and state['result'] == opening['result']
    from clicomap.assistant.forecast_action_rule_question import resolve as resolve_rules
    from clicomap.reporting.forecast_action_rule_replay import changed_dates

    _, comparison, _ = resolve_rules(state['result']['document'], state['forecast_context']['replay_choice'])
    changed = changed_dates(comparison, comparison['base_rule'])
    assert changed and all(row.label.startswith(changed[0]['date']) for row in run['checks'])
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state.saved)', default_timeout=60)
    app.session_state['saved'] = state
    app.run()
    assert not app.exception
    first = next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert '176,000,000원' in first and '차량 운행제한 점예측' in first
    assert '496,000,000' not in first
    next(button for button in app.button if button.label=='모형 설명 열기').click().run()
    assert not app.exception
    chart = next(item for item in app.get('plotly_chart') if item.key == 'cw_model_replay_budget')
    assert json.loads(chart.proto.spec)['data'][0]['y'] == [day['remaining_krw']/1e6 for day in run['daily']]


@pytest.mark.parametrize('funded', [False, True])
def test_scenario_projection_preserves_only_the_selected_cases_actual_constraints(opening, funded):
    from clicomap.planning.forecast_decision import validate_replay

    state = opening
    if funded:
        unphased = OPENING.replace('분할 지급: 2026-01-01 2억원, 2026-03-01 3억원.', '')
        state = ask(ask(None, unphased), '총예산 5억원 중 도로 살수 전용 재원 1억원을 남겨줘. 부족하면 공통 예산으로 보태줘.')
        assert state['result'], state['clarification']
    doc = state['result']['document']
    before = deepcopy(doc)
    for index, case in enumerate(doc['policy_replay']['scenarios']):
        run = scenario(doc, index)
        validate_replay(run['request'])
        assert run['stats'] == case
        assert sum(day['spent_krw'] for day in run['daily']) == case['spent_krw']
        columns = build(state['result'], forecast_run=run)
        assert next(row.expression for row in columns[2] if row.label == '가정 비용') == f"{case['spent_krw']:,}원"
        if case.get('calendar_profile') == 'open':
            assert 'availability' not in run['request']
        if case.get('release_profile') == 'upfront':
            assert {row['date'] for row in run['request']['releases']} == {doc['start']}
        if funded:
            assert ('funding' in run['request']) == (case['plan_id'] in ('joint_reserved', 'open_joint_reserved'))
            displayed_conditions = ' '.join(value for _, value in run['conditions'])
            if 'funding' in run['request']:
                assert '도로 살수 전용 100,000,000원' in displayed_conditions
                assert '공통 400,000,000원' in displayed_conditions
                assert '전용 조치 부족분 공통 보충' in displayed_conditions
            else:
                assert '전체 공통 예산' in displayed_conditions
    assert doc == before


def test_pending_rule_keeps_the_same_question_in_the_calculation_record(opening):
    state = ask(opening, '조치별 경보 기준 비교')
    run = resolve(state['result']['document'], state['forecast_context'])
    assert '어느 경보 기준' in run['prompt']
    columns = build(state['result'], forecast_run=run)
    assert columns[1][0].expression == run['prompt']
    assert all('496,000,000' not in item.expression for column in columns for item in column)


def test_selected_date_substitutes_only_that_days_actual_dispatch(opening):
    state = ask(ask(opening, '차량 운행제한은 점예측, 도로 살수는 예측 상한으로 비교해줘'), '예보는 Timestral로')
    dates = ask(state, DATES['upper'])
    run = resolve(dates['result']['document'], dates['forecast_context'])
    day = next(row['date'] for row in run['daily'] if row['spent_krw'])
    focused = ask(dates, day+' 근거 보기')
    trial = resolve(focused['result']['document'], focused['forecast_context'])
    assert len(trial['daily']) == 1 and trial['focus_date'] == day
    columns = build(focused['result'], forecast_run=trial)
    assert columns[0][0].expression == '충남 당진시 · '+day
    assert trial['stats']['spent_krw'] == trial['daily'][0]['spent_krw']
    assert trial['stats']['spent_krw'] == sum(row['response_days']*action['daily_cost_krw']
        for row, action in zip(trial['stats']['action_counts'], trial['request']['actions'], strict=True))


def test_vote_change_replays_the_new_required_count_for_the_same_saved_result(opening):
    state = ask(opening, '예보 4개 중 2개 이상이 경보를 내면 대응해줘')
    first = resolve(state['result']['document'], state['forecast_context'])
    changed = ask(state, '예보 네 개 가운데 세 개가 발동 기준을 만족할 때만 대응해줘')
    run = resolve(changed['result']['document'], changed['forecast_context'])
    status, exact, _ = resolve_vote(changed['result']['document'], changed['forecast_context']['replay_choice'])
    assert status == 'result' and run['stats'] == exact['stats']
    assert ('예보 합의', '4개 중 3개 이상') in run['conditions']
    assert run['daily'] != first['daily'] and changed['result'] == state['result']
    columns = build(changed['result'], forecast_run=run)
    assert columns[1][1].analysis_value == f"{run['stats']['spent_krw']:,} 원"


def test_result_selection_uses_current_comparison_without_a_post_calculation_call(opening, monkeypatch):
    from clicomap.assistant import provider

    pending = ask(opening, '차량 운행제한은 점예측, 도로 살수는 상한 기준으로 비교해줘')
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')

    def choose(*args, **kwargs):
        pytest.fail('Known model name input must not send calculated metrics to the LLM')

    monkeypatch.setattr(provider, 'request_json', choose)
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    state = respond(pending, '예보는 Timestral로', inputs, use_llm=True, config=config, today='2026-11-18')
    comparison = resolve(state['result']['document'], state['forecast_context'])
    assert comparison['stats']['spent_krw'] == 176_000_000
    assert 'ai_reply' not in state


def test_groq_can_resolve_an_ordinal_from_the_followup_comparison_prompt(opening, monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs, confirmation_prompt

    pending = ask(opening, '차량 운행제한은 점예측, 도로 살수는 상한 기준으로 비교해줘')
    assert not pending['clarification'] and 'Timestral' in confirmation_prompt(pending)['choices'][0]
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    monkeypatch.setattr(provider, 'request_json', lambda *args, **kwargs: {'choice_number': 2})
    held = respond(pending, '첫 번째로 해 주세요.', inputs, use_llm=True, config=config, today='2026-11-18')
    assert held['result'] == pending['result'] and held['forecast_context'] == pending['forecast_context']
    assert held['extraction']['failure_code'] == 'choice_not_confirmed'
    monkeypatch.setattr(provider, 'request_json', lambda *args, **kwargs: {'choice_number': 1})
    chosen = respond(held, '첫 번째로 해 주세요.', inputs, use_llm=True, config=config, today='2026-11-18')
    assert applied_ai_inputs(chosen) == 1
    run = resolve(chosen['result']['document'], chosen['forecast_context'])
    assert run['stats']['spent_krw'] == 176_000_000


def test_budget_followup_records_the_confirmed_minimum_and_fixed_amount(opening):
    from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST

    state = ask(ask(opening, '차량 운행제한은 점예측, 도로 살수는 상한 기준으로 비교해줘'), '예보는 Timestral로')
    goal = ask(state, '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
    assert '마지막 지급액만' in goal['messages'][-1]['content']
    ready = ask(goal, CONFIRM_LAST)
    run = resolve(ready['result']['document'], ready['forecast_context'])
    assert run['request']['budget_krw'] == 200_000_000
    assert sum(row['amount_krw'] for row in run['request']['releases']) == 200_000_000
    assert run['stats']['events_served'] >= 5 and run['stats']['non_events_served'] <= 12
    fixed = ask(ready, '3억 2천만 원으로 비교해줘')
    fixed_run = resolve(fixed['result']['document'], fixed['forecast_context'])
    assert fixed_run['request']['budget_krw'] == 320_000_000
    assert sum(row['amount_krw'] for row in fixed_run['request']['releases']) == 320_000_000
    columns = build(fixed['result'], forecast_run=fixed_run)
    assert next(item.expression for item in columns[0] if item.label == '총 예산') == '320,000,000원'


def test_ai_confirmation_of_payment_scope_is_bound_to_the_offered_condition(opening, monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    selected = ask(ask(opening, '차량 운행제한은 점예측, 도로 살수는 상한 기준으로 비교해줘'), '예보는 Timestral로')
    pending = ask(selected, '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')

    def accept(_, payload, schema, **kwargs):
        assert payload['offered_option'] == CONFIRM_LAST and '마지막 지급액' in payload['confirmation_prompt']
        return {'accepted': True}

    monkeypatch.setattr(provider, 'request_json', accept)
    state = respond(pending, '네, 그렇게 해 주세요.', inputs, use_llm=True, config=config, today='2026-11-18')
    assert applied_ai_inputs(state) == 1
    run = resolve(state['result']['document'], state['forecast_context'])
    assert run['request']['budget_krw'] == 200_000_000
