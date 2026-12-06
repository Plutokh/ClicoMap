"""The first record must follow the actual comparison, selected date and constraints."""
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider
from clicomap.assistant.grounded_reply import confirmation_prompt, applied_ai_inputs
from clicomap.reporting.forecast_comparison_record import select
from forecast_record_support import ask, project, funded_state, ADVANCE_OPENING, NOTICE, CANDIDATES, PAIR


@pytest.fixture(scope='module')
def funded():
    return funded_state()


@pytest.fixture(scope='module')
def frontier(funded):
    return ask(ask(funded, '공지일 후보의 대응·비용 절충 비교'), '최소 충족 예산으로')


@pytest.fixture(scope='module')
def operation(frontier):
    return ask(ask(frontier, '후보 3번'), PAIR)


@pytest.fixture(scope='module')
def clock(operation):
    state = operation
    for text in ('하루 일찍 판단하면 같은 예산에서 대응이 어떻게 달라져?', '예보 관측 시점만 비교', '도로 살수'):
        state = ask(state, text)
    return state


def expressions(run, column):
    return [row.expression for row in run['columns'][column]]


def test_outstanding_budget_uses_the_real_prompt_and_options_not_the_old_base_case(funded):
    state = ask(funded, '공지일 후보의 대응·비용 절충 비교')
    run = project(state)
    assert '어느 한 금액' in run['prompt'] and 'columns' not in run
    assert run['prompt_choices'] == ['기존 예산으로', '최소 충족 예산으로']
    assert confirmation_prompt(state) == dict(prompt=run['prompt'], choices=run['prompt_choices'])


def test_frontier_uses_the_real_552_million_cost_ledger_and_an_explicit_goal(frontier):
    before = deepcopy(frontier)
    run = project(frontier)
    assert run['method_id'] == 'forecast_frontier' and run['request']['budget_krw'] == 552_000_000
    assert any('고농도 대응 ≥ 9일' in text and '평상시 대응 ≤ 20일' in text for text in expressions(run, 0))
    assert run['stats']['spent_krw'] == sum(row['spent_krw'] for row in run['service_rows'])
    assert '절충 후보' in expressions(run, 2)[0]
    assert frontier == before


def test_excluded_candidate_shows_the_specific_unsatisfied_model_and_threshold(frontier):
    state = ask(frontier, '후보 12번은 왜 제외됐어?')
    run = project(state)
    assert run['scenario_selection'] == dict(case=12, model='ridge_pm')
    assert any('8일 (목표 9일 이상)' in text for text in expressions(run, 1))
    assert '기존 목표 미충족' in expressions(run, 2)[0]
    assert state['result'] == frontier['result']


def test_all_model_pareto_dominance_is_grounded_in_actual_candidates(frontier):
    run = project(frontier)
    result = run['detail_source']['detail']['result']
    excluded = next(row for row in result['rows'].values() if row['dominators'])
    chosen = select(frontier['result']['document'], run, case=excluded['index'])
    assert '비교한 예보·항목에서 우세' in expressions(chosen, 2)[0]
    assert any('엄격히 개선' in text for text in expressions(chosen, 1))
    assert chosen['stats']['spent_krw'] == sum(row['spent_krw'] for row in chosen['service_rows'])
    broken = deepcopy(run)
    model = chosen['scenario_selection']['model']
    broken['detail_source']['detail']['result']['rows'][excluded['index']]['by_model'][model]['cost'] += 1
    with pytest.raises(ValueError, match='원장'):
        select(frontier['result']['document'], broken, case=excluded['index'])


def test_pivot_to_forecast_comparison_keeps_the_fixed_budget_selected_candidate_and_back_history(frontier):
    from clicomap.assistant.forecast_operation_question import BACK
    selected = ask(frontier, '후보 12번')
    state = ask(selected, PAIR)
    choice = state['forecast_context']['replay_choice']
    assert choice['notice_scope']['notice_amount'] == 552_000_000
    assert choice['forecast_operation_pair']['case'] == 12
    assert project(state)['method_id'] == 'forecast_operation'
    restored = ask(state, BACK)
    assert restored['forecast_context']['replay_choice'] == selected['forecast_context']['replay_choice']
    assert project(restored)['scenario_selection']['case'] == 12


def test_operation_separates_real_cost_difference_accuracy_and_actual_mismatched_response_dates(operation):
    run = project(operation)
    assert run['method_id'] == 'forecast_operation' and run['request']['budget_krw'] == 552_000_000
    assert '10 − 12 = -2일' in expressions(run, 1)
    assert '549,000,000 − 547,000,000 = +2,000,000원' in expressions(run, 1)
    other = select(operation['result']['document'], run, model='boosted_pm')
    assert other['stats']['spent_krw'] == 547_000_000
    assert '비선형 회귀' in run['metrics'][1]['basis'] and 'Timestral' not in run['metrics'][1]['basis']
    assert any('120일' in text and 'µg/m³' in text for text in expressions(run, 1))


def test_clock_clarification_can_be_selected_by_an_llm_without_resetting_the_comparison(operation, monkeypatch):
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    seen = []
    def choose(instructions, payload, schema, **kwargs):
        if 'choice_number' in schema['properties']:
            seen.append(payload)
            return dict(choice_number=1 if len(seen)==1 else 2)
        return dict(lead=payload['options'][0]['key'])
    monkeypatch.setattr(provider, 'request_json', choose)
    state = ask(operation, '하루 일찍 판단하면 같은 예산에서 대응이 어떻게 달라져?')
    assert len(project(state)['prompt_choices']) == 3
    state = ask(state, '첫 번째로 해 주세요.', use_llm=True, config=config)
    assert applied_ai_inputs(state) == 1 and '어느 조치' in project(state)['prompt']
    state = ask(state, '두 번째로 해 주세요.', use_llm=True, config=config)
    run = project(state)
    assert applied_ai_inputs(state) == 1 and run['method_id'] == 'forecast_clock'
    assert run['request']['budget_krw'] == 552_000_000 and run['stats']['spent_krw'] == 545_000_000


def test_timing_records_use_complete_before_and_after_ledgers_and_gained_lost_days(clock):
    run = project(clock)
    assert run['method_id'] == 'forecast_clock'
    assert run['stats']['events_served'] == 9 and run['stats']['spent_krw'] == 545_000_000
    assert '10 + 1 − 2 = 9일' in expressions(run, 1)
    assert '545,000,000 − 549,000,000 = -4,000,000원' in expressions(run, 1)
    before = select(clock['result']['document'], run, method='before')
    assert before['stats']['events_served'] == 10 and before['stats']['spent_krw'] == 549_000_000
    assert '1일 전 관측' in ' '.join(expressions(before, 0))
    assert '2일 전 관측' in ' '.join(expressions(run, 0))


@pytest.mark.parametrize('question', ['2026년 4월 4일 도로 살수 판단 근거 보여줘', '2026-04-04 도로 살수 판단 근거를 알려줘'])
def test_natural_day_evidence_stays_in_the_changed_timing_and_exposes_the_actual_cash(clock, question):
    state = ask(clock, question)
    run = project(state)
    assert state['forecast_context']['replay_choice']['clock_scope']['notice_clock']['day_focus']
    assert run['stats']['spent_krw'] == 2_000_000
    assert '9,000,000원 / 4,000,000원' in expressions(run, 2)
    assert all('0 / 0일' not in text for text in expressions(run, 2))
    assert any('2026-04-02' in text for text in expressions(run, 0))
    assert state['result'] == clock['result']


def test_skill_is_recomputed_on_exactly_matched_observations_and_changes_with_sample(operation):
    state = ask(operation, '전날 고농도일 포함률과 대응을 비교해줘')
    run = project(state)
    assert run['method_id'] == 'forecast_skill'
    assert run['scenario_selection']['horizon'] == 1 and run['scenario_selection']['sample'] is True
    assert any('/ 25' in text for text in expressions(run, 1))
    other = select(state['result']['document'], run, horizon=2, sample=False)
    assert any('/ 120' in text for text in expressions(other, 1))
    assert other['columns'] != run['columns']
    assert other['detail_source']['detail']['result']['skill'][2]['scores'][False]['evidence']['block_days'] == 7


def test_operation_episodes_use_actual_onset_rows_and_day_followup_does_not_remain_in_episode_view(clock):
    state = ask(clock, '고농도 첫날과 이틀 안 대응을 비교해줘')
    run = project(state)
    assert run['method_id'] == 'forecast_episode'
    assert any('시작 10건' in text for text in expressions(run, 0))
    state = ask(state, '2026년 4월 4일 도로 살수 판단 근거 보여줘')
    assert project(state)['method_id'] == 'forecast_clock'
    assert not state['forecast_context']['replay_choice']['clock_scope']['notice_clock'].get('episode_view')


def test_joint_timing_uses_four_distinct_complete_ledgers_and_displays_the_nonadditive_term():
    opening = ADVANCE_OPENING.replace('차량 운행제한은 이틀 전 관측까지', '차량 운행제한은 전날 관측까지')
    opening = opening.replace('차량 운행제한 이틀 전 확정', '차량 운행제한 전날 확정')
    state = None
    for text in (opening+' 환급은 취소 후 3일 뒤.', NOTICE,
        CANDIDATES.replace('최소 9일', '최소 7일').replace('최대 20일', '최대 23일'),
        '같은 후보 예보별 비교', PAIR, '후보 3번',
        '차량 운행제한과 도로 살수의 판단 시점을 각각 바꿀 때와 함께 바꿀 때 비교해줘',
        '예보와 예약 확정일을 함께 앞당겨 비교'):
        state = ask(state, text)
    run = project(state)
    assert run['method_id'] == 'forecast_clock' and run['scenario_selection']['method'] == 'joint'
    detail = run['detail_source']['detail']
    assert any(any(model['interaction'].values()) for model in detail['models'])
    expected = detail['models'][0]['scenarios']
    for side in ('base', 'first', 'second', 'joint'):
        changed = select(state['result']['document'], run, method=side)
        assert changed['stats']['spent_krw'] == expected[side]['spent_krw']
        assert changed['stats']['spent_krw'] == sum(row['spent_krw'] for row in changed['service_rows'])
    assert any('동시 변경−개별 변경 합' in row.label for row in run['columns'][1])
    changed = ask(state, '비선형 회귀에서 2월 14일 도로 살수는 왜 예산이 부족했어?')
    focused = project(changed)
    assert '3,000,000원 / 4,000,000원' in expressions(focused, 2)
    assert next(row['value'] for row in focused['metrics'] if row['label'] == '해당 확인 시점 자금 부족액') == 1_000_000


def test_plain_forecast_operations_keep_the_real_plan_and_prior_cash_out_of_today():
    opening = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응 일정을 비교해줘. '
        '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
        '전날 관측까지, 예측 상한 기준, 예산 2억원. 같은 날 여러 조치 시행. 차량 운행제한 우선. '
        '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
        '분할 지급: 2026-01-01 8천만원, 2026-03-01 1억2천만원')
    state = ask(ask(None, opening), PAIR)
    run = project(state)
    assert run['method_id'] == 'forecast_operation'
    assert run['request']['budget_krw'] == 200_000_000
    dates = ask(state, '실제 대응이 달라진 날짜 보기')
    listed = project(dates)
    assert listed['scenario_selection']['method'] is None
    picked = select(dates['result']['document'], listed, method=0)
    assert picked['columns'] != listed['columns']
    cash = ask(ask(state, '시행 전 예산 사용 내역 보기'), '3월 24일')
    record = project(cash)
    assert record['method_id'] == 'forecast_operation'
    assert record['metrics'][0]['label'] == '집행 전 전체 계정 가용액'
    values = record['detail_source']['detail']['cash']
    first = values['cash'][0]
    assert record['metrics'][0]['value'] == first['paid']-first['high_spent']-first['ordinary_spent']


def test_notice_date_and_each_requested_metric_are_computed_from_the_same_actual_samples(operation):
    state = ask(operation, '실제 대응이 달라진 날짜 보기')
    run = project(state)
    assert run['method_id'] == 'forecast_operation' and run['scenario_selection']['method'] == 0
    assert len(run['columns'][2]) == 3
    for question in ('전날 전체 관측일 과소예측과 대응을 비교해줘',
                     '이틀 전 고농도일 구간 점수와 대응을 비교해줘',
                     '전날 고농도일 평균오차와 대응을 비교해줘'):
        focused = ask(operation, question)
        record = project(focused)
        assert record['method_id'] == 'forecast_skill'
        assert any('첫 예보−둘째' in row.label for row in record['columns'][1])


def two_screens(state, renderer):
    app = AppTest.from_string('import streamlit as st\n'
        'from clicomap.dashboard.model_implementation import render as implementation\n'
        f'from clicomap.dashboard.{renderer} import render as analysis\n'
        'saved=st.session_state.saved\n'
        'screen=st.segmented_control("screen", ["analysis","implementation"], default="analysis")\n'
        'if screen=="analysis":\n'
        ' analysis(saved["result"]["document"],saved["forecast_context"]["replay_choice"],saved["result"]["seal"])\n'
        'else: implementation(saved)', default_timeout=60)
    app.session_state['saved'] = state
    app.session_state['cw_thread_id'] = 'comparison-view-proof'
    return app.run()


def test_frontier_selection_is_the_same_in_analysis_and_first_record(frontier):
    app = two_screens(frontier, 'forecast_notice_frontier_view')
    assert not app.exception
    next(x for x in app.segmented_control if x.label == '절충 비교 보기').set_value('후보 근거').run()
    next(x for x in app.selectbox if x.label == '확인할 후보').set_value(12).run()
    app.segmented_control[0].set_value('implementation').run()
    assert not app.exception
    assert next(x for x in app.selectbox if x.label == '계산 기록의 공지일 후보').value == 12
    assert '8일 (목표 9일 이상)' in next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    next(x for x in app.selectbox if x.label == '계산 기록의 공지일 후보').set_value(1).run()
    app.segmented_control[0].set_value('analysis').run()
    assert not app.exception
    assert next(x for x in app.selectbox if x.label == '확인할 후보').value == 1


def test_skill_panel_horizon_and_sample_survive_screen_round_trips(operation):
    app = two_screens(operation, 'forecast_notice_operation_view')
    assert not app.exception
    next(x for x in app.segmented_control if x.label == '공지 후보 비교 보기').set_value('skill').run()
    next(x for x in app.segmented_control if x.label == '예보 관측 시점').set_value(2).run()
    next(x for x in app.segmented_control if x.label == '비교할 관측일').set_value(True).run()
    app.segmented_control[0].set_value('implementation').run()
    assert not app.exception
    assert next(x for x in app.selectbox if x.label == '계산 기록의 관측 시점').value == 2
    assert next(x for x in app.selectbox if x.label == '계산 기록의 평가 표본').value is True
    next(x for x in app.selectbox if x.label == '계산 기록의 평가 표본').set_value(False).run()
    app.segmented_control[0].set_value('analysis').run()
    assert not app.exception
    assert next(x for x in app.segmented_control if x.label == '비교할 관측일').value is False


@pytest.mark.parametrize('screen', ['frontier', 'operation', 'clock'])
def test_new_current_records_show_equations_code_and_actual_chart(frontier, operation, clock, screen):
    states = dict(frontier=frontier, operation=operation, clock=clock)
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
        'render(st.session_state.saved)', default_timeout=60)
    app.session_state['saved'] = states[screen]
    app.run()
    assert not app.exception
    summary = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert '552,000,000원' in summary and '500,000,000원' not in summary
    next(button for button in app.button if button.label == '모형 설명 열기').click().run()
    assert not app.exception
    assert any(node.key == 'cw_model_current_comparison' for node in app.get('plotly_chart'))
