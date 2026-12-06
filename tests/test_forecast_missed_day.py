from copy import deepcopy

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_missed_day_question import BACK, REASONS, _choose_day, requested, review
from clicomap.assistant.forecast_response_weight_question import PEAK
from clicomap.planning.forecast_response_weight import review as weight_review
from portfolio_support import resources


OPENING = (
    '울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
    '차량 운행제한과 도로 살수. 차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. '
    '도로 살수 발동 기준 55µg/m³ 이상. 전날 관측까지, 예측 상한 기준, 예산 2억원. '
    '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
    '분할 지급: 2026-01-01 8천만원, 2026-03-01 1억2천만원'
)


def test_focus_uses_only_exact_local_date_questions_and_rechecks_ambiguity():
    prior = dict(response_weight=True, missed_peak=True)
    assert requested('왜 2026-3-24를 놓쳤어?', prior)['missed_day']['parts'] == [2026, 3, 24]
    assert requested('3월 24일은 왜 대응하지 않았어?', prior)['missed_day']['parts'] == [3, 24]
    assert requested('왜 2026-3-24에 놓쳤나요?', prior)['missed_day']['parts'] == [2026, 3, 24]
    assert requested('2026-03-24 미대응 이유', prior)['missed_day']['parts'] == [2026, 3, 24]
    assert requested('왜 3월 24일에 대응을 못했어? 예산은 3억으로 바꿔줘', prior) is None
    assert requested('왜 그날 대응 안 했어?', dict(prior, notice_weight=True)) is None
    dates = ('2025-03-24', '2026-03-24', '2026-03-27')
    assert _choose_day(dates, {'parts': [3, 24]}, ())[2] == dates[:2]
    assert _choose_day(dates, {'parts': [2026, 3, 24]}, ())[0] == dates[1]
    assert _choose_day(dates, {'parts': [2, 31]}, ())[1] == '달력에 있는 날짜를 다시 알려주세요.'
    assert _choose_day(dates, {'parts': [], 'repeat': dates[2]}, dates[:2])[0] == dates[2]
    assert _choose_day(dates, {'parts': []}, dates[:1])[0] == dates[0]
    assert _choose_day(dates, {'parts': []}, ())[0] is None


def test_missed_peak_followup_asks_then_explains_from_unchanged_replay(monkeypatch):
    from streamlit.testing.v1 import AppTest

    data = resources()
    opening = respond(None, OPENING, data, today='2026-11-10')
    assert opening['result'], opening.get('clarification')
    saved = deepcopy(opening['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Use the saved ledger without a forecast or provider call')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)

    def follow(state, question):
        value = respond(state, question, data, today='2026-11-10', use_llm=True, config=object())
        assert value['result'] == saved and value['revision'] == opening['revision']
        return value

    peak = follow(opening, PEAK)
    pending = follow(peak, '왜 그날 대응 안 했어?')
    assert '어느 날' in pending['messages'][-1]['content']
    pending_choice = pending['forecast_context']['replay_choice']
    doc = saved['document']
    replay = doc['policy_replay']
    group = weight_review(replay, None)['groups'][0]
    assert review(doc, group, pending_choice['missed_day'])['choices'] == ('2026-03-24', '2026-03-27')

    detail = follow(pending, '3월 24일이요')
    choice = detail['forecast_context']['replay_choice']
    assert choice['missed_day']['resolved'] == '2026-03-24'
    report = review(doc, group, choice['missed_day'])
    assert report['observed'] == pytest.approx(72.020833)
    assert report['clock'] == '2026-03-23' and report['budget'] == 200_000_000
    assert report['high'] and '72.0µg/m³' in detail['messages'][-1]['content']
    archived = {row['model']: row for row in replay['daily']
                if row['date'] == '2026-03-24' and row['plan_id'] == group['plan_id'] and row['rule'] == 'upper'}
    for row, model in zip(report['records'], ('boosted_pm', 'persistence'), strict=True):
        record = archived[model]
        assert row['forecast'] == record['forecast'] and row['reason'] == REASONS[record['reason']]
        assert row['available'] == record['available_krw'] + record['spent_krw']
        assert [entry['status'] for entry in row['actions']] == [REASONS[value] for value in record['actions'].values()]
        assert any('55' in action['threshold'] for action in row['actions'])

    again = follow(detail, '그날은 왜 대응을 못했어?')
    assert again['forecast_context']['replay_choice']['missed_day']['resolved'] == '2026-03-24'
    outside = follow(again, '왜 2027년 3월 24일을 놓쳤어?')
    assert '그 날짜의 관측·예보가 없습니다' in outside['messages'][-1]['content']
    corrected = follow(outside, '3월 27일')
    assert '63.1µg/m³' in corrected['messages'][-1]['content']
    restored = follow(corrected, BACK)
    assert restored['forecast_context']['replay_choice'] == peak['forecast_context']['replay_choice']

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.regional_forecast_answer import render_replay\n'
                              'render_replay(st.session_state.result, choice=st.session_state.choice)', default_timeout=60)
    app.session_state['result'] = saved
    app.session_state['choice'] = pending_choice
    app.run()
    assert not app.exception and {'2026-03-24', '2026-03-27'} <= {button.label for button in app.button}
    app.session_state['choice'] = choice
    app.run()
    assert not app.exception and app.subheader[0].value == '미대응일 판단 근거'
    assert list(app.dataframe[0].value.columns) == ['예보 · 경보', '예보값(µg/m³)', '모의 판정', '집행 전 가용액']
