"""Current burden and day records must use the same actual fixed-budget replay."""
from copy import deepcopy
import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.forecast_response_weight_question import requested, PEAK
from clicomap.reporting.forecast_comparison_record import resolve, select
from forecast_record_support import ask, project, weighted, day, WEIGHT, NOTICE, CANDIDATES


def test_full_subject_particle_and_explicit_weight_are_understood():
    assert requested(WEIGHT)['ratio'] == '2'
    assert requested(WEIGHT.replace('미대응이', '미대응은').replace('2배', '0.5배'))['ratio'] == '0.5'
    assert requested(WEIGHT.replace('2배', '-1배'))['ratio'] is None


def test_weighted_record_uses_552_million_the_actual_counts_and_exact_minimax(weighted):
    before = deepcopy(weighted)
    run = project(weighted)
    assert run['method_id'] == 'forecast_weight'
    assert run['request']['budget_krw'] == 552_000_000
    assert run['columns'][0][2].expression == '552,000,000원'
    assert run['columns'][1][0].expression == '25 − 10 = 15일'
    assert run['columns'][1][1].expression == '15 × 2 + 16 = 46점'
    assert run['columns'][1][2].expression == 'max(46, 41, 46, 36) = 46점'
    assert run['columns'][2][-1].expression == '547,000,000원'
    changed = select(weighted['result']['document'], run, model='ridge_pm')
    assert changed['columns'][1][1].expression == '16 × 2 + 14 = 46점'
    assert changed['columns'][2][-1].expression == '552,000,000원'
    assert weighted == before


def test_missing_candidate_is_a_real_question_without_old_budget_metrics(weighted):
    from clicomap.assistant.grounded_reply import confirmation_prompt

    pending = ask(weighted, '4월 4일은 왜 대응하지 않았어?')
    run = project(pending)
    assert run['prompt'] == '어느 공지일 후보의 판단을 볼까요?'
    assert run['prompt_choices'] == [f'후보 {i}번' for i in range(1, 13)]
    assert set(run) == {'prompt', 'prompt_choices'}
    assert confirmation_prompt(pending)['choices'] == run['prompt_choices']


def test_notice_cancellation_explains_deposit_refund_and_calendar_date(day):
    run = project(day)
    assert run['method_id'] == 'forecast_day'
    assert run['scenario_selection']['action'] == 'water' and run['scenario_selection']['model'] == 'timestral_pm'
    assert run['stats']['spent_krw'] == 2_000_000
    equations = [row.expression for row in run['columns'][1]]
    assert '4,000,000 − 2,000,000 = 2,000,000원' in equations
    assert '2026-04-04 + 3일 = 2026-04-07' in equations
    assert any(row.expression == '2,000,000원 · 2026-04-07' for row in run['columns'][2])
    assert run['chart'] == dict(kind='settlement', hold=4_000_000, refund=2_000_000, spent=2_000_000)
    assert run['request']['budget_krw'] == 552_000_000


def test_cash_view_checks_the_exact_checkpoint_and_calendar_skip_does_not_invent_a_check(day):
    cash = ask(day, '4월 4일 도로 살수 예산 흐름 보기')
    run = project(cash)
    assert run['chart']['kind'] == 'cash_gate'
    record, = run['service_rows']
    for row in record['cash_evidence'].values():
        assert row['paid_krw'] == sum(row[key] for key in ('available_krw', 'held_self_krw', 'held_other_krw', 'pending_refund_krw', 'spent_krw'))
    excluded = select(cash['result']['document'], run, action='traffic')
    assert excluded['columns'][2][0].expression == '운영일 제외'
    assert not excluded['service_rows'][0].get('cash_evidence')
    assert all('지급액 검산' not in row.label for row in excluded['columns'][1])


@pytest.mark.parametrize('question', ['환급은 언제 들어와?', '취소된 예약금은 언제 돌아와?', '환급액은 얼마를 돌려받아?'])
def test_refund_followup_keeps_the_case_day_and_actual_transfer_date(day, question):
    state = ask(day, question)
    run = project(state)
    assert '2026-04-07' in state['messages'][-1]['content']
    assert run['stats']['spent_krw'] == 2_000_000
    assert run['scenario_selection']['action'] == 'water'
    assert state['result'] == day['result']


def test_real_ordinal_interface_preserves_twelve_candidates_and_rejects_a_different_model_choice(weighted, monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import confirmed_choice, applied_ai_inputs

    pending = ask(weighted, '4월 4일은 왜 대응하지 않았어?')
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    seen = []

    def choose(instructions, payload, schema, **kwargs):
        seen.append(payload)
        return dict(choice_number=3)

    monkeypatch.setattr(provider, 'request_json', choose)
    state = ask(pending, '세 번째로 해 주세요.', use_llm=True, config=config)
    assert applied_ai_inputs(state) == 1
    assert project(state)['stats']['spent_krw'] == 2_000_000
    assert len(seen[0]['options']) == 12
    assert confirmed_choice(pending, '열두 번째로 해 주세요.', config) is False
    monkeypatch.setattr(provider, 'request_json', lambda *args, **kwargs: dict(choice_number=12))
    assert confirmed_choice(pending, '열두 번째로 해 주세요.', config) == '후보 12번'


def test_plain_weight_and_missed_day_use_their_own_selected_model_and_day():
    opening = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응 일정을 비교해줘. '
               '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
               '전날 관측까지, 예측 상한 기준, 예산 2억원. 같은 날 여러 조치 시행. 차량 운행제한 우선. '
               '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
               '분할 지급: 2026-01-01 8천만원, 2026-03-01 1억2천만원')
    state = ask(None, opening)
    saved = deepcopy(state['result'])
    state = ask(state, WEIGHT)
    run = project(state)
    assert run['method_id'] == 'forecast_weight' and run['request']['budget_krw'] == 200_000_000
    assert run['stats']['spent_krw'] == sum(row['spent_krw'] for row in run['daily'])
    assert run['columns'][1][0].expression.endswith(f'= {run["stats"]["observed_events"]-run["stats"]["events_served"]}일')
    peaks = ask(state, PEAK)
    pending = ask(peaks, '왜 그날 대응 안 했어?')
    assert '어느 날' in project(pending)['prompt']
    focused = ask(pending, '3월 24일이요')
    record = project(focused)
    assert record['method_id'] == 'forecast_day' and record['daily'][0]['date'] == '2026-03-24'
    assert record['stats']['spent_krw'] == record['daily'][0]['spent_krw']
    assert focused['result'] == saved


@pytest.mark.parametrize('kind', ['weight', 'day'])
def test_current_record_renders_the_correct_equations_sources_and_chart(weighted, day, kind):
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state.saved)', default_timeout=60)
    app.session_state['saved'] = weighted if kind == 'weight' else day
    app.run()
    assert not app.exception
    summary = next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert '552,000,000원' in summary and '500,000,000원' not in summary
    assert ('15 × 2 + 16 = 46점' if kind == 'weight' else '2026-04-04 + 3일 = 2026-04-07') in summary
    next(button for button in app.button if button.label == '모형 설명 열기').click().run()
    assert not app.exception
    plot = next(node for node in app.get('plotly_chart') if node.key == 'cw_model_current_comparison')
    values = json.loads(plot.proto.spec)['data'][0]['y']
    assert values == ([46., 41., 46., 36.] if kind == 'weight' else [4., 2., 2.])
    assert any('def '+('review' if kind == 'weight' else '_settle') in node.value for node in app.code)
