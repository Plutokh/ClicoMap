"""Compound edits are atomic and analysis/implementation select the same evidence."""
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider
from clicomap.assistant.forecast_weight_edit import requested
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.forecast_comparison_record import select
from forecast_record_support import ask, project, weighted, day


QUESTIONS = ('예산은 6억원으로, 3배로 비교해줘',
             '3배로, 예산은 6억원으로 비교해줘',
             '예산 6억원으로 고농도일 미대응이 평상시 시행보다 3배 더 부담이면 뭐가 나아?',
             '예산은 6억원으로, 부담은 3배로 비교해줘')


@pytest.mark.parametrize('text', QUESTIONS)
def test_both_explicit_conditions_change_together_and_keep_the_original_pay_dates(weighted, text):
    before = deepcopy(weighted)
    state = ask(weighted, text)
    scope = state['forecast_context']['replay_choice']
    run = project(state)
    assert scope['ratio'] == '3' and scope['notice_amount'] == 600_000_000
    assert run['request']['budget_krw'] == 600_000_000
    assert run['request']['releases'] == [dict(date='2026-01-01', account='shared', amount_krw=200_000_000),
                                          dict(date='2026-03-01', account='shared', amount_krw=400_000_000)]
    assert '3배' in run['columns'][0][-1].expression
    assert state['result'] == weighted['result'] and weighted == before


@pytest.mark.parametrize('text', ['예산 6억원, 3배, 환급은 5일 뒤로 바꿔줘',
    '예산 6억원 또는 3배로 비교해줘', '예산 6억원이나 7억원, 3배로 비교해줘',
    '예산 9억원, 3배로 비교해줘', '예산 6억원, -1배로 비교해줘',
    '예산 6억원, 3배 말고 4배로 비교해줘'])
def test_ambiguous_or_extra_edits_do_not_partially_apply_or_show_the_old_numeric_result(weighted, text):
    state = ask(weighted, text)
    scope = state['forecast_context']['replay_choice']
    assert scope['notice_amount'] == 552_000_000 and scope['ratio'] == '2'
    assert project(state)['prompt'] and 'columns' not in project(state)
    assert state['result'] == weighted['result']


def test_real_interpreter_must_return_both_grounded_fields_before_they_are_applied(weighted, monkeypatch):
    scope = weighted['forecast_context']['replay_choice']
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    text = QUESTIONS[0]
    candidate = requested(text, scope)
    calls = []

    def extract(instructions, payload, schema, **kwargs):
        calls.append(payload)
        assert payload == dict(question=text)
        return deepcopy(candidate['edit_evidence'])

    monkeypatch.setattr(provider, 'request_json', extract)
    state = ask(weighted, text, use_llm=True, config=config)
    assert applied_ai_inputs(state) == 2
    assert project(state)['request']['budget_krw'] == 600_000_000
    assert len(calls) == 1
    wrong = dict(candidate['edit_evidence'], response_weight_ratio='4')
    monkeypatch.setattr(provider, 'request_json', lambda *a, **k: wrong)
    rejected = ask(weighted, text, use_llm=True, config=config)
    assert rejected['forecast_context']['replay_choice']['notice_amount'] == 552_000_000
    assert rejected['forecast_context']['replay_choice']['ratio'] == '2'
    assert '아직 바꾸지' in project(rejected)['prompt']
    assert applied_ai_inputs(rejected) == 0
    assert rejected['extraction']['interpreter'] == 'llm_rejected'
    assert rejected['result'] == weighted['result']
    followup = ask(rejected, '4월 4일은 왜 대응하지 않았어?')
    assert project(followup)['prompt'] == '어느 공지일 후보의 판단을 볼까요?'
    chosen = ask(followup, '후보 3번')
    assert project(chosen)['request']['budget_krw'] == 552_000_000
    assert chosen['forecast_context']['replay_choice']['ratio'] == '2'


def test_semantic_number_format_and_a_larger_verbatim_quote_are_grounded_but_a_wrong_number_is_retried(weighted, monkeypatch):
    from clicomap.assistant.forecast_weight_edit import interpret

    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    text = '예산은 6억원으로, 부담은 3배로 비교해줘'
    scope = requested(text, weighted['forecast_context']['replay_choice'])
    good = dict(budget_krw=600_000_000, response_weight_ratio='3.00', budget_quote='예산은 6억원으로', ratio_quote='부담은 3배로')
    replies = iter([dict(good, budget_krw=60_000_000), good])
    monkeypatch.setattr(provider, 'request_json', lambda *a, **k: next(replies))
    extraction = interpret(text, scope, config)
    assert extraction['ai_attempts'] == 2
    assert extraction['ai_updates'] == dict(budget_krw=600_000_000, response_weight_ratio='3')
    monkeypatch.setattr(provider, 'request_json', lambda *a, **k: dict(good, ratio_quote='없는 문구'))
    with pytest.raises(provider.ProviderError):
        interpret(text, scope, config)


def test_corrected_compound_and_later_individual_edit_do_not_keep_an_old_issue(weighted):
    pending = ask(weighted, '예산 9억원, 3배로 비교해줘')
    corrected = ask(pending, QUESTIONS[0])
    assert project(corrected)['request']['budget_krw'] == 600_000_000
    single = ask(corrected, '예산은 7억원으로 비교해줘')
    assert project(single)['request']['budget_krw'] == 700_000_000
    assert single['forecast_context']['replay_choice']['ratio'] == '3'
    assert 'edit_evidence' not in single['forecast_context']['replay_choice']


def test_followup_confirmation_does_not_claim_the_previous_turns_budget_and_ratio_as_new_ai_inputs(weighted, monkeypatch):
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    evidence = requested(QUESTIONS[0], weighted['forecast_context']['replay_choice'])['edit_evidence']
    def extract(instructions, payload, schema, **kwargs):
        fields = schema['properties']
        if 'budget_krw' in fields:
            return deepcopy(evidence)
        if 'choice_number' in fields:
            return dict(choice_number=3)
        return dict(lead=payload['options'][0]['key'])
    monkeypatch.setattr(provider, 'request_json', extract)
    state = ask(weighted, QUESTIONS[0], use_llm=True, config=config)
    assert applied_ai_inputs(state) == 2
    pending = ask(state, '4월 4일은 왜 대응하지 않았어?', use_llm=True, config=config)
    assert applied_ai_inputs(pending) == 0
    chosen = ask(pending, '세 번째로 해 주세요.', use_llm=True, config=config)
    assert applied_ai_inputs(chosen) == 1
    assert [row['key'] for row in chosen['extraction']['proposals']] == ['confirmed_choice']
    assert not chosen['extraction'].get('ai_updates') and not chosen['extraction'].get('applied_fields')
    assert project(chosen)['request']['budget_krw'] == 600_000_000


def app_for(state):
    app = AppTest.from_string('import streamlit as st\n'
        'from clicomap.dashboard.forecast_response_weight_view import render as analysis\n'
        'from clicomap.dashboard.model_implementation import render as implementation\n'
        'saved=st.session_state.saved\n'
        'screen=st.segmented_control("screen", ["analysis","implementation"], default="analysis")\n'
        'if screen=="analysis":\n'
        ' analysis(saved["result"]["document"],saved["forecast_context"]["replay_choice"],saved["result"]["seal"],"당진시")\n'
        'else: implementation(saved)', default_timeout=60)
    app.session_state['saved'] = state
    app.session_state['cw_thread_id'] = 'weighted-selection-proof'
    return app.run()


def control(app, label):
    return next(box for box in app.selectbox if box.label == label)


def test_notice_case_selection_survives_panel_changes_and_round_trip_to_implementation(weighted):
    app = app_for(weighted)
    assert not app.exception
    next(x for x in app.segmented_control if x.label == '공지 후보 부담 보기').set_value('예보별').run()
    control(app, '확인할 공지일 조합').set_value(1).run()
    selection = app.session_state['cw_forecast_record_selection']['selection']
    selected = selection['case']
    app.segmented_control[0].set_value('implementation').run()
    assert not app.exception
    assert control(app, '계산 기록의 공지일 후보').value == selected
    first = control(app, '계산 기록의 공지일 후보').options[0]
    control(app, '계산 기록의 공지일 후보').select(first).run()
    selected = control(app, '계산 기록의 공지일 후보').value
    app.segmented_control[0].set_value('analysis').run()
    assert not app.exception
    choice = control(app, '확인할 공지일 조합').value
    assert selected == app.session_state['cw_forecast_record_selection']['selection']['case']
    next(x for x in app.segmented_control if x.label == '공지 후보 부담 보기').set_value('놓친 농도').run()
    assert not app.exception
    assert control(app, '농도를 비교할 공지일 조합').value == choice


def test_day_action_and_cash_stage_use_the_same_checkpoint_in_both_screens(day):
    state = ask(day, '3월 24일 차량 운행제한 예산 흐름 보기')
    app = app_for(state)
    assert not app.exception
    stage = next(x for x in app.segmented_control if x.label == '잔액 확인 시점')
    stage.set_value('decision').run()
    app.segmented_control[0].set_value('implementation').run()
    assert not app.exception
    assert control(app, '계산 기록의 잔액 확인 시점').value == 'decision'
    summary = next(x.proto.body for x in app.get('html') if 'cw-calculation-record' in x.proto.body)
    assert '사전 확정 직전' in summary
    control(app, '계산 기록의 잔액 확인 시점').set_value('service').run()
    app.segmented_control[0].set_value('analysis').run()
    assert not app.exception
    assert next(x for x in app.segmented_control if x.label == '잔액 확인 시점').value == 'service'
    app.segmented_control[0].set_value('implementation').run()
    control(app, '계산 기록의 조치').set_value('water').run()
    app.segmented_control[0].set_value('analysis').run()
    assert not app.exception
    assert next(x for x in app.segmented_control if x.label == '조치').value == 'water'


def test_each_cash_stage_is_exact_and_a_missing_stage_is_not_replaced_with_another(day):
    cash = ask(day, '1월 5일 차량 운행제한 예산 흐름 보기')
    run = project(cash)
    source = run['weight_source']['report']['day_review']['evidence']
    missing = 0
    for (_, action), group in source.items():
        all_stages = {stage for item in group['models'] for stage in item['ledger'].get('cash_evidence', {})}
        for item in group['models']:
            checks = item['ledger'].get('cash_evidence', {})
            for stage in all_stages:
                selected = select(cash['result']['document'], run, action=action, model=item['model'],
                                  **{'cash_stage_' + action: stage})
                expressions = [x.expression for x in selected['columns'][2]]
                if stage in checks:
                    point = checks[stage]
                    assert f'{point["available_krw"]:,}원 / {point["required_krw"]:,}원' in expressions
                    assert selected['chart']['when'].startswith(point['date'])
                else:
                    missing += 1
                    assert any('이 단계에 도달하지 않음' in text for text in expressions)
                    assert not any(x.label.startswith('당시 가용액') for x in selected['columns'][2])
    assert missing > 0
