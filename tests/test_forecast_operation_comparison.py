from copy import deepcopy
import csv
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_operation_question import BACK, BASE, DATES, OPEN, SCORE, requested, review
from clicomap.reporting.forecast_operation_comparison import build, export
from portfolio_support import resources


OPENING = (
    '울산 남구 2025년 1월부터 12월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
    '차량 운행제한과 도로 살수. 차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. '
    '도로 살수 발동 기준 55µg/m³ 이상. 전날 관측까지, 예측 상한 기준, 예산 2억원. '
    '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
    '분할 지급: 2025-01-01 8천만원, 2025-03-01 1억2천만원'
)
PAIR = ['timestral_pm', 'boosted_pm']
QUESTION = 'Timestral과 비선형 회귀 중 더 정확한 쪽이 고농도일에 더 많이 대응했어?'


def test_read_only_question_leaves_new_policy_conditions_to_intake():
    assert requested(QUESTION)['models'] == PAIR
    assert requested(QUESTION + ' 예산을 3억원으로 늘려줘') is None
    assert requested(QUESTION + ' 운영일을 평일로 바꿔줘') is None
    assert requested('Chronos와 Timestral과 비선형 회귀의 정확도·대응을 비교해줘')['issue']
    assert requested(DATES) is None
    assert requested(BASE)['from_base']
    assert requested('고농도 첫날에는 얼마나 대응했어?')['view'] == 'episodes'
    assert requested('고농도 첫날 대응을 비교하고 예산을 3억으로 바꿔줘') is None
    assert requested('고농도 2일 연속일 때만 대응해줘') is None
    assert requested('고농도 첫날 대응으로 실제 농도가 얼마나 줄었어?') is None


def test_accuracy_reversal_and_daily_dispatch_use_one_frozen_policy(monkeypatch):
    from streamlit.testing.v1 import AppTest

    data = resources()
    initial = respond(None, OPENING, data, today='2026-11-10')
    assert initial['result'], initial.get('clarification')
    saved = deepcopy(initial['result'])

    def forbidden(*args, **kwargs):
        raise AssertionError('Use the saved policy and archive')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)

    def follow(state, text):
        value = respond(state, text, data, today='2026-11-10', use_llm=True, config=object())
        assert value['result'] == saved and value['revision'] == initial['revision']
        return value

    pending = follow(initial, OPEN)
    assert '예보 두 가지' in pending['messages'][-1]['content']
    opened = follow(pending, 'Timestral과 비선형 회귀')
    assert '평균오차는 비선형 회귀 쪽이 작았고' in opened['messages'][-1]['content']
    direct = follow(initial, QUESTION)
    scope = direct['forecast_context']['replay_choice']
    assert scope == opened['forecast_context']['replay_choice']
    doc = saved['document']
    info = review(doc, scope['forecast_operation_pair'])
    report = info['report']
    a, b = report['cases']
    assert report['budget'] == a['spending'] == b['spending'] == 200_000_000
    assert (a['served'], b['served']) == (2, 0)
    assert a['mae'] == pytest.approx(4.75, abs=.01) and b['mae'] == pytest.approx(4.69, abs=.01)
    assert report['first_only'] == 2 and report['second_only'] == 0
    assert report['evidence']['rows'][0]['change'] == pytest.approx(a['mae']-b['mae'])
    assert a['cpu_ms'] > b['cpu_ms']
    records = list(csv.DictReader(StringIO(export(report, '울산 남구').decode('utf-8-sig'))))
    assert len(records) == 2*len(report['changed'])
    assert sum(int(row['시행 여부']) for row in records if row['고농도 기준일'] == '1') == 2
    assert all(row['총예산(원)'] == '200000000' for row in records)
    wrong = deepcopy(doc)
    wrong['policy_replay']['daily'][0]['forecast'] += 1
    with pytest.raises(ValueError, match='보관 예보'):
        build(wrong, PAIR)

    dates = follow(direct, DATES)
    assert '만 대응한 날은 2일' in dates['messages'][-1]['content']
    scores = follow(dates, SCORE)
    assert scores['forecast_context']['replay_choice']['forecast_operation_pair']['view'] == 'skill'
    assert 'replay_choice' not in follow(scores, BACK)['forecast_context']
    episode = follow(direct, '고농도 첫날과 이틀 안에는 얼마나 대응했어?')
    episode_choice = episode['forecast_context']['replay_choice']
    assert episode_choice['forecast_operation_pair']['view'] == 'episodes'
    assert episode_choice['forecast_operation_pair']['models'] == PAIR
    assert '첫날 대응' in episode['messages'][-1]['content'] and '이틀 안 대응' in episode['messages'][-1]['content']
    for case in report['cases']:
        counts = report['episodes']['cases'][case['model']]
        assert counts['first'] + counts['continued'] == case['served']

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.regional_forecast_answer import render_replay\n'
                              'render_replay(st.session_state.result, choice=st.session_state.choice)', default_timeout=60)
    app.session_state['result'] = saved
    app.session_state['choice'] = scope
    app.run()
    assert not app.exception and app.subheader[0].value == '예보 정확도와 대응 차이'
    assert list(app.dataframe[0].value.columns) == ['예보', '평균오차', '고농도 / 평상시 대응', '모의 집행액']
    app.session_state['choice'] = dates['forecast_context']['replay_choice']
    app.run()
    assert not app.exception and list(app.dataframe[0].value.columns) == ['날짜', '관측 농도', '첫 방법', '둘째 방법']
    app.session_state['choice'] = episode_choice
    app.run()
    assert not app.exception and list(app.dataframe[0].value.columns) == ['예보·변경안', '첫날 대응', '이틀 안 대응', '지속일 대응']
    assert [row.label for row in app.get('download_button')] == ['고농도 날짜 근거 CSV']
