from copy import deepcopy
import csv
from io import StringIO

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_operation_cash_question import OPEN
from clicomap.assistant.forecast_operation_question import requested, review
from clicomap.reporting.forecast_operation_cash import build, export
from portfolio_support import resources


OPENING = ('울산 남구 2025년 1월부터 12월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 대응 일정을 비교해줘. '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '전날 관측까지, 예측 상한 기준, 예산 2억원. 같은 날 여러 조치 시행. 차량 운행제한 우선. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 분할 지급: 2025-01-01 8천만원, 2025-03-01 1억2천만원')


def test_cash_intake_keeps_other_scenarios_and_budget_changes_separate():
    pair = {'forecast_operation_pair': {'view': 'overview', 'models': ['timestral_pm', 'boosted_pm']}}
    assert requested('1월 21일은 왜 예산이 부족했어?', pair)['cash_focus'] == {'parts': [1, 21]}
    assert requested('1월 21일은 왜 예산이 부족했어? 예산을 3억원으로 늘려줘', pair) is None
    assert requested('1월 21일은 왜 예산이 부족했어?', dict(pair, notice_scope={'notice_weight': True})) is None
    assert requested('그날 전에 평상시에 얼마 썼어?', pair)['cash_focus'] == {'parts': []}


def test_cash_uses_only_spending_before_the_date_and_checks_released_cash():
    rows = [dict(day='2026-01-01', high=False, alternatives=[dict(spent_krw=20, remaining_krw=80, released_today_krw=40,
                      cumulative_release_krw=40, available_krw=20, unreleased_krw=60, reason='responded')]),
            dict(day='2026-01-02', high=True, alternatives=[dict(spent_krw=20, remaining_krw=60, released_today_krw=0,
                      cumulative_release_krw=40, available_krw=0, unreleased_krw=60, reason='responded')])]
    case = build(rows, [{'model': 'timestral_pm'}], 100, '2026-01-02')[0]
    assert (case['ordinary_spent'], case['high_spent'], case['available'], case['today_spent']) == (20, 0, 20, 20)
    rows[1]['alternatives'][0]['available_krw'] += 1
    with pytest.raises(ValueError, match='일별 지급'):
        build(rows, [{'model': 'timestral_pm'}], 100, '2026-01-02')


def test_comparison_explains_prior_spending_without_rescoring_or_changing_the_plan(monkeypatch):
    data = resources()
    first = respond(None, OPENING, data, today='2026-11-10')
    previous = respond(first, 'Timestral과 비선형 회귀 중 더 정확한 쪽이 고농도일에 더 많이 대응했어?', data,
                       today='2026-11-10')
    document = deepcopy(previous['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('A dated cash explanation does not need another provider or forecast evaluation')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    monkeypatch.setattr('clicomap.reporting.forecast_operation_comparison.differences', forbidden)

    def ask(state, question):
        return respond(state, question, data, today='2026-11-10', use_llm=True, config=object())

    pending = ask(previous, OPEN)
    assert '어느 날짜까지' in pending['messages'][-1]['content']
    focus = ask(pending, '1월 21일')
    scope = focus['forecast_context']['replay_choice']
    report = review(document['document'], scope['forecast_operation_pair'])['cash']
    assert focus['result'] == document and focus['revision'] == first['revision']
    assert report['day'] == '2025-01-21' and report['observed'] == pytest.approx(60.1, abs=.1)
    assert [row['available'] for row in report['cash']] == [40_000_000, 0]
    assert all(row['unreleased'] == 120_000_000 and row['paid'] == 80_000_000 for row in report['cash'])
    assert all(sum(item['amount'] for item in row['prior']) == row['paid'] - row['available'] for row in report['cash'])
    assert all(item['date'] < report['day'] for row in report['cash'] for item in row['prior'])
    assert '40,000,000원' in focus['messages'][-1]['content'] and '120,000,000원' in focus['messages'][-1]['content']
    assert '지급 전 가용액 부족' in focus['messages'][-1]['content']
    csv_rows = list(csv.DictReader(StringIO(export(report, '울산').decode('utf-8-sig'))))
    assert len(csv_rows) == sum(len(row['prior']) for row in report['cash']) + 10
    assert [row['금액(원)'] for row in csv_rows if row['구분'] == '집행 전 가용액'] == ['40000000', '0']
    assert ask(focus, '그날 전에 평상시에 얼마 썼어?')['forecast_context']['replay_choice'] == scope

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.regional_forecast_answer import render_replay\n'
                              'render_replay(st.session_state.result, choice=st.session_state.choice)', default_timeout=60)
    app.session_state['result'] = document
    app.session_state['choice'] = scope
    app.run()
    assert not app.exception
    assert list(app.dataframe[0].value.columns) == ['예보', '이전 평상시', '이전 고농도일', '미지급', '당일 가용액']
    assert [button.label for button in app.get('download_button')] == ['이전 집행 CSV']
