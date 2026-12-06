from copy import deepcopy
from datetime import date, timedelta
from fractions import Fraction

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_response_weight_question import ASK, BACK, OPEN, requested
from clicomap.dashboard.forecast_response_weight_view import export
from clicomap.planning.forecast_response_weight import review
from portfolio_support import resources


def test_exact_score_crossings_and_matching_saved_day_controls():
    scenarios, daily = [], []
    for key, served in [('a', (1,)), ('b', (1, 2, 4, 5)), ('c', tuple(range(1, 9)))]:
        scenario = dict(model=key, label=key, rule='upper', plan_id='joint')
        scenarios.append(dict(scenario, days=8, observed_events=3, events_served=sum(d <= 3 for d in served),
                              non_events_served=sum(d > 3 for d in served), spent_krw=len(served)))
        for day in range(1, 9):
            previous = date(2026, 1, day) - timedelta(days=1)
            daily.append(dict(scenario, date=f'2026-01-{day:02}', latest_observation_date=previous.isoformat(),
                              observed=50 if day <= 3 else 20, observed_event=day <= 3, responded=day in served,
                              spent_krw=int(day in served)))
    replay = dict(request={'budget_krw': 8}, scenarios=scenarios, daily=daily)
    for weight, leaders in [(1, ['a']), (2, ['a', 'b']), (Fraction(5, 2), ['b']), (3, ['b', 'c']), (4, ['c'])]:
        result = review(replay, Fraction(weight))
        group, = result['groups']
        assert [row['model'] for row in group['leaders']] == leaders
        assert [row['weight'] for row in group['crossings']] == [2, 3]
        assert group['rows'][0]['score'] == min(2 * weight, weight + 2, 5)
    assert export(result, group, '합성 사례').decode('utf-8-sig').count('전환점') == 4

    mismatch = deepcopy(replay)
    mismatch['daily'][-1]['latest_observation_date'] = '2026-01-06'
    with pytest.raises(ValueError, match='관측 시점'):
        review(mismatch, Fraction(2))
    mismatch = deepcopy(replay)
    mismatch['scenarios'][1]['spent_krw'] += 1
    with pytest.raises(ValueError, match='기간 합계'):
        review(mismatch, Fraction(2))


@pytest.mark.parametrize('question,ratio', [
    ('고농도일을 놓치는 게 평상시 시행보다 2배 더 부담이면 뭐가 나아?', '2'),
    ('같은 예산에서, 고농도일을 놓치는 게 평상시 시행보다 두 배 더 부담이면 뭐가 나아?', '2'),
    ('고농도 미대응 1일의 부담이 기준 밖 대응 1일보다 0.25배라면 어떤 예보가 나아?', '0.25'),
])
def test_explicit_policy_weights(question, ratio):
    assert requested(question)['ratio'] == ratio
    assert requested(question + ' 예산을 1억원으로 바꿔줘') is None


def test_ambiguous_weight_and_follow_up_stay_in_the_selected_result():
    pending = requested(OPEN)
    assert requested('2배') is None
    assert requested('2배요', pending)['ratio'] == '2'
    assert requested('그럼 다섯 배로 바꾸면?', pending)['ratio'] == '5'
    assert requested('2000배요', pending)['issue']
    assert requested('고농도 놓치는 게 평상시 시행보다 두 배와 세 배 중 어떻게 비교돼?')['ratio'] is None
    assert requested('고농도 놓치는 게 평상시 시행보다 두 배 더 부담이면 비교하지 마') is None


def test_local_dialogue_and_result_use_one_frozen_policy(monkeypatch):
    from streamlit.testing.v1 import AppTest

    data = resources()
    opening = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
               '차량 운행제한과 도로 살수. 차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. '
               '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원. '
               '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
               '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원')
    state = respond(None, opening, data, today='2026-11-10')
    assert state['result'], state.get('clarification')
    saved = deepcopy(state['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Use the saved ledger and local interpretation')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    replies = []
    for question in (OPEN, '두 배요', '몇 배부터 달라져?', '그럼 다섯 배로 바꾸면?'):
        state = respond(state, question, data, today='2026-11-10', use_llm=True, config=object())
        assert state['result'] == saved
        replies.append(state['messages'][-1]['content'])
    assert replies[0] == ASK and '2배로 비교' in replies[1] and '17/7배' in replies[2] and '5배로 비교' in replies[3]
    choice = state['forecast_context']['replay_choice']
    replay = saved['document']['policy_replay']
    assert len(review(replay, Fraction(5))['groups'][0]['rows']) == 4

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.regional_forecast_answer import render_replay\n'
                              'render_replay(st.session_state.result, choice=st.session_state.choice)', default_timeout=60)
    app.session_state['result'] = saved
    app.session_state['choice'] = choice
    app.run()
    assert not app.exception and app.subheader[0].value == '대응 부담 비교'
    assert list(app.dataframe[0].value.columns) == ['예보 · 경보', '미대응 / 기준 밖', '부담 점수', '가정 집행액']
    assert [item.label for item in app.get('download_button')] == ['비교 CSV 저장']
    returned = respond(state, BACK, data, today='2026-11-10', use_llm=True, config=object())
    assert returned['result'] == saved and 'replay_choice' not in returned['forecast_context']
