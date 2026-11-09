from copy import deepcopy

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_rank_question import RANK_DATES, RANK_OVERVIEW, requested_evidence
from clicomap.planning.forecast_policy_choice import review
from clicomap.planning.forecast_policy_rank_evidence import reversals, trace
from portfolio_support import resources


QUESTION = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
            '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
            '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
            '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
            '분할 지급: 2026-01-01 1천만원, 2026-04-30 4억9000만원')
TARGET = '예보가 달라져도 기준일에 5일 이상 대응하는 시행안 중 비용이 적은 건 뭐야?'
REVERSAL_QUESTION = QUESTION.replace('1천만원, 2026-04-30 4억9000만원', '2억원, 2026-03-01 3억원')


def ask(state, text, **options):
    return respond(state, text, resources(), today='2026-11-09', **options)


def _replay():
    replay = dict(request=dict(rules=['upper'], budget_krw=100), scenarios=[], daily=[])
    response_days = {('first', 'A'): {1, 2}, ('first', 'B'): {2}, ('second', 'A'): {2}, ('second', 'B'): {1, 3}}
    for (method, plan), served in response_days.items():
        replay['scenarios'].append(dict(model=method, label=method, rule='upper', plan=plan, plan_id=plan,
            days=4, observed_events=3, events_served=len(served), non_events_served=0, spent_krw=5*len(served)))
        for i in range(1, 5):
            response = i in served
            replay['daily'].append(dict(model=method, rule='upper', plan_id=plan, date=f'2025-01-0{i}',
                latest_observation_date=f'2024-12-{26+i}', observed=45 if i<4 else 20, observed_event=i<4,
                forecast=60 if method=='first' else 58, responded=response, actions={'road_dust': 'responded' if response else 'budget'},
                reason='responded' if response else 'budget', spent_krw=5 if response else 0, remaining_krw=90))
    return replay


def test_strict_reversal_explains_only_dates_that_change_the_margin():
    replay = _replay()
    result = review(replay, 'upper')
    assert reversals(result) == [(('A', 'B'), ('first', 'second'))]
    plans, methods = reversals(result)[0]
    evidence = trace(replay, 'upper', plans, methods)
    assert evidence['margins'] == (-1, 1)
    assert [(row['date'], row['margins']) for row in evidence['changes']] == [
        ('2025-01-01', (-1, 1)), ('2025-01-02', (0, -1)), ('2025-01-03', (0, 1))]
    assert evidence['observed'] == 3
    broken = deepcopy(replay)
    broken['daily'][0]['observed'] += 1
    with pytest.raises(ValueError, match='관측'):
        trace(broken, 'upper', plans, methods)
    broken = deepcopy(replay)
    broken['daily'][0]['date'] = '2025-01-05'
    with pytest.raises(ValueError, match='날짜'):
        trace(broken, 'upper', plans, methods)
    broken = deepcopy(replay)
    broken['daily'][0]['spent_krw'] += 1
    with pytest.raises(ValueError, match='집행액'):
        trace(broken, 'upper', plans, methods)


def test_rank_request_keeps_prior_scope_and_never_treats_an_edit_as_read_only():
    scope = {'minimum': 5, 'models': ['first', 'second']}
    assert requested_evidence(RANK_DATES, None) == {'rank_evidence': True}
    assert requested_evidence('순위가 바뀐 날짜와 이유를 보여줘', scope) == {**scope, 'rank_evidence': True}
    assert requested_evidence('예보마다 정책 순위가 왜 달라?', None) == {'rank_evidence': True}
    assert requested_evidence('순위가 바뀐 날짜와 이유를 보여줘', None) is None
    assert requested_evidence(RANK_OVERVIEW, {**scope, 'rank_evidence': True}) == {**scope, 'rank_evidence': False}
    for edit in ('예산 3억원으로 바꿔줘', '2025년으로 다시 계산해줘', '예측 상한 말고 점예측으로'):
        assert requested_evidence(f'{RANK_DATES}. {edit}', scope) is None


def test_rank_question_reuses_the_existing_confirmation_and_signed_result(monkeypatch):
    from clicomap.assistant.forecast_policy_choice_question import CONFIRM_METHODS

    def forbidden(*args, **kwargs):
        raise AssertionError('The rank trace requires no provider')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    initial = ask(None, QUESTION)
    assert initial['result'], initial['clarification']
    target = ask(initial, TARGET)
    pending = ask(target, RANK_DATES)
    assert pending['result']==initial['result'] and pending['revision']==initial['revision']
    assert '예보 방법 두 가지 이상' in pending['messages'][-1]['content']
    expanded = ask(pending, CONFIRM_METHODS, use_llm=True, config=object())
    assert expanded['result'] and expanded['forecast_context']['replay_choice']['minimum']==5
    assert expanded['forecast_context']['replay_choice']['rank_evidence']
    assert '고농도일 대응 순위' in expanded['messages'][-1]['content']
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    opened = ask(expanded, RANK_DATES, use_llm=True, config=object())
    assert opened['result'] == expanded['result'] and opened['revision'] == expanded['revision']


def test_actual_archive_reversal_displays_daily_action_reasons_directly(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.assistant.forecast_policy_choice_question import CONFIRM_METHODS
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (resources(), []))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=90).run()
    for text in (REVERSAL_QUESTION, TARGET, CONFIRM_METHODS, RANK_DATES):
        app.chat_input(key='cw_message').set_value(text).run()
        assert not app.exception
    assert not app.tabs and any(item.value=='시행안 순위가 바뀐 이유' for item in app.subheader)
    frame = next(item.value for item in app.dataframe if '조치 결과' in item.value)
    assert len(frame) == 4 and frame['조치 결과'].str.contains('차량 운행제한').any()
    selector = next(item for item in app.selectbox if item.label=='차이에 영향을 준 관측 기준일')
    assert all('관측' in label and 'B−A' in label for label in selector.options)
    next(button for button in app.button if button.label=='시행안 요약').click().run()
    assert not app.exception and app.tabs[0].label=='시행안의 예보 차이'
