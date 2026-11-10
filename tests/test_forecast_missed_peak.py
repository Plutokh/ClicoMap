from copy import deepcopy
import csv
from fractions import Fraction
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve as action_resolve
from clicomap.assistant.forecast_notice_response_weight_input import DATES, date_reply, resolve
from clicomap.assistant.forecast_response_weight_question import PEAK, peak_pair, requested
from clicomap.dashboard.forecast_notice_response_weight_view import export as notice_export
from clicomap.dashboard.forecast_response_weight_view import export
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_response_weight import highest_missed, review
from portfolio_support import ADVANCE_OPENING, resources


def test_highest_missed_uses_earliest_of_tied_observed_dates():
    assert highest_missed([]) is None
    assert highest_missed([('2026-01-03', 72), ('2026-01-01', 41), ('2026-01-02', 72)]) == {
        'date': '2026-01-02', 'observed': 72, 'days': 2,
    }
    with pytest.raises(ValueError, match='관측 농도'):
        highest_missed([('2026-01-01', float('nan'))])
    assert requested('고농도일 중 대응하지 못한 날의 최고 관측 농도를 알려줘')['missed_peak']
    assert requested('놓친 날 중 최고 농도도 알려줘')['missed_peak']
    assert requested(PEAK + ' 예산을 8억으로 변경') is None


def test_same_spending_and_day_counts_can_hide_a_different_peak(monkeypatch):
    from streamlit.testing.v1 import AppTest

    data = resources()
    opening = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
               '차량 운행제한과 도로 살수. 차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. '
               '도로 살수 발동 기준 55µg/m³ 이상. 전날 관측까지, 예측 상한 기준, 예산 2억원. '
               '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
               '분할 지급: 2026-01-01 8천만원, 2026-03-01 1억2천만원')
    original = respond(None, opening, data, today='2026-11-10')
    assert original['result'], original.get('clarification')
    saved = deepcopy(original['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Use the saved ledger and local interpretation')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    state = respond(original, PEAK, data, today='2026-11-10', use_llm=True, config=object())
    assert state['result'] == saved and state['revision'] == original['revision']
    choice = state['forecast_context']['replay_choice']
    assert choice['missed_peak'] and choice['ratio'] is None

    replay = saved['document']['policy_replay']
    comparison = review(replay, None)
    group = comparison['groups'][0]
    assert not group['leaders'] and not group['crossings']
    first, second = peak_pair(group['rows'])
    assert first['missed'] == second['missed'] == 11
    assert first['ordinary'] == second['ordinary'] == 8
    assert first['spent_krw'] == second['spent_krw'] == 200_000_000
    assert {row['peak']['date'] for row in (first, second)} == {'2026-03-24', '2026-03-27'}
    answer = state['messages'][-1]['content']
    assert '72.0µg/m³ (2026-03-24)' in answer and '63.1µg/m³ (2026-03-27)' in answer
    assert all(row['score'] is None for row in group['rows'])

    csv_rows = list(csv.DictReader(StringIO(export(comparison, group, '울산 남구').decode('utf-8-sig'))))
    assert {row['미대응 최고 농도 날짜'] for row in csv_rows} >= {'2026-03-24', '2026-03-27'}
    assert all(not row['부담 점수'] and not row['가중치'] and None not in row for row in csv_rows)

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.regional_forecast_answer import render_replay\n'
                              'render_replay(st.session_state.result, choice=st.session_state.choice)', default_timeout=60)
    app.session_state['result'] = saved
    app.session_state['choice'] = choice
    app.run()
    assert not app.exception and app.subheader[0].value == '미대응일 농도 비교'
    assert list(app.dataframe[0].value.columns) == ['예보 · 경보', '미대응 / 기준 밖', '놓친 최고 농도', '모의 집행액']
    assert [item.label for item in app.get('download_button')] == ['비교 CSV 저장']

    ranked = respond(state, '두 배요', data, today='2026-11-10', use_llm=True, config=object())
    assert ranked['result'] == saved and ranked['forecast_context']['replay_choice']['ratio'] == '2'
    assert '2배로 비교' in ranked['messages'][-1]['content']


def test_notice_peaks_follow_the_confirmed_budget_and_same_observations(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    cached = {}

    def resolver(doc, choice):
        key = fingerprint(choice)
        if key not in cached:
            cached[key] = action_resolve(doc, choice)
        return cached[key]

    def ask(state, question):
        return respond(state, question, data, today='2026-11-10', use_llm=state is not None,
                       config=object() if state is not None else None, action_review_resolver=resolver)

    state = ask(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.')
    saved = deepcopy(state['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Use the saved forecasts and local interpretation')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    for question in (
        '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
        '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. 고농도 최소 9일, 평상시 최대 20일',
        '같은 후보 예보별 비교',
        '예산을 8억원까지 늘리면 목표를 맞출 수 있어?',
        PEAK,
    ):
        state = ask(state, question)
        assert state['result'] == saved
    scope = state['forecast_context']['replay_choice']
    assert scope['missed_peak'] and scope['notice_amount'] is None and scope['ratio'] is None
    assert '어느 한 금액' in state['messages'][-1]['content']
    status, prompt, options = resolve(saved['document'], scope, resolver)
    assert status == 'prompt' and '미대응일 농도' in prompt
    assert options == ('기존 예산으로', '최소 충족 예산으로')
    date_scope = date_reply(DATES, scope)
    assert date_scope['compare_notice_dates'] and not date_scope['missed_peak']
    assert resolve(saved['document'], date_scope, resolver)[0] == 'prompt'
    state = ask(state, options[1])
    scope = state['forecast_context']['replay_choice']
    status, report, _ = resolve(saved['document'], scope, resolver)
    assert status == 'result' and report['weight'] is None and report['budget'] == 552_000_000
    assert not report['leaders'] and len(report['eligible']) == 6
    assert '놓친 최고 관측 농도' in state['messages'][-1]['content']
    events = {day: obs for day, (obs, high) in report['observations'].items() if high}
    for candidate in report['eligible']:
        for row in candidate['forecasts']:
            served = {day for day, _, status, *_ in row['trace'] if status == 'responded'}
            assert row['peak']['observed'] == max(events[day] for day in events.keys() - served)
            assert row['score'] is None
    rows = list(csv.DictReader(StringIO(notice_export(report, '당진시').decode('utf-8-sig'))))
    assert len(rows) == 48 and all(not row['예보 부담 점수'] and None not in row for row in rows)
    assert any(row['미대응 최고 농도 날짜'] for row in rows)

    before = len(cached)
    ranked = ask(state, '두 배요')
    scope = ranked['forecast_context']['replay_choice']
    status, after, _ = resolve(saved['document'], scope, resolver)
    assert status == 'result' and after['weight'] == Fraction(2) and len(cached) == before
    assert ranked['result'] == saved and after['budget'] == report['budget']
