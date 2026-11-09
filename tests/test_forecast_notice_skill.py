from copy import deepcopy
from csv import DictReader
from io import StringIO

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import resolve
from clicomap.dashboard.forecast_notice_skill_view import export
from portfolio_support import ADVANCE_OPENING, resources


def test_notice_budget_compares_matching_forecast_dates_and_keeps_the_policy_result(monkeypatch):
    data = resources()
    data['regions'].append(dict(code='44270', name='충청남도 당진시'))
    state = respond(None, ADVANCE_OPENING + ' 환급은 취소 후 3일 뒤.', data, today='2026-11-10')
    frozen = deepcopy(state['result'])

    def unavailable(*args, **kwargs):
        raise AssertionError('Use the frozen forecast evidence and local routing')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unavailable)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unavailable)
    for question in (
        '차량 운행제한은 3월 31일 중단한다고 3월 30일에 공지하고, 도로 살수는 4월 4일부터 5일까지 중단한다고 4월 4일에 공지하면?',
        '공지일 후보 비교: 차량 운행제한 3월 28일부터 31일까지, 도로 살수 4월 2일부터 4일까지. 고농도 최소 9일, 평상시 최대 20일',
        '예산을 8억원까지 늘리면 목표를 맞출 수 있어?',
        '비교에 쓴 예보 성능 근거',
    ):
        state = respond(state, question, data, today='2026-11-10', use_llm=True, config=object())
        assert state['result'] == frozen
    assert '4개 예보를 같은 날짜의 관측과 비교' in state['messages'][-1]['content']
    status, result, _ = resolve(frozen['document'], state['forecast_context']['replay_choice'])
    assert status == 'advance'
    single = result['notice_search']
    assert single['budget_review']['minimum'] == 500_000_000 and not single.get('models')
    assert single['show_forecast_evidence'] and len(single['forecast_evidence']['rows']) == 8
    state = respond(state, '같은 후보 예보별 비교', data, today='2026-11-10', use_llm=True, config=object())
    state = respond(state, '비교에 쓴 예보 성능 근거', data, today='2026-11-10', use_llm=True, config=object())
    assert state['result'] == frozen
    status, result, _ = resolve(frozen['document'], state['forecast_context']['replay_choice'])
    assert status == 'advance'
    review = result['notice_search']
    assert review['show_forecast_evidence'] and review['budget_review']['minimum'] == 552_000_000
    evidence = review['forecast_evidence']
    assert evidence['horizons'] == (1, 2) and evidence['threshold'] == '35µg/m³ 초과' and evidence['rule'] == 'upper'
    rows = {(row['horizon'], row['model']): row for row in evidence['rows']}
    assert len(rows) == 8 and all(row['n'] == 120 and row['event_n'] == 25 for row in rows.values())
    assert rows[1, 'boosted_pm']['mae'] == pytest.approx(7.59093851853284)
    assert rows[2, 'timestral_pm']['mae'] == pytest.approx(9.511456312504084)
    assert rows[2, 'boosted_pm']['misses'] == 0 and rows[2, 'boosted_pm']['false_alarms'] == 92
    assert rows[1, 'timestral_pm']['event_hits'] == 20 and rows[2, 'timestral_pm']['event_hits'] == 17
    assert rows[1, 'persistence']['cpu_ms'] < rows[1, 'timestral_pm']['cpu_ms']
    csv = list(DictReader(StringIO(export(evidence).decode('utf-8-sig'))))
    assert len(csv) == 8 and {row['마지막 관측까지 간격(일)'] for row in csv} == {'1', '2'}

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.forecast_notice_funding_view import render\n'
                              'render(st.session_state.review, "fixture")', default_timeout=60)
    app.session_state['review'] = review
    app.run()
    assert not app.exception and app.segmented_control(key='notice_funding_panel_fixture').value == '예보 성능'
    assert '22/25' in app.dataframe[0].value['기준일 포함'].tolist()
    app.selectbox(key='notice_forecast_horizon_fixture').select(2).run()
    app.segmented_control(key='notice_forecast_skill_fixture').set_value('경보·시간').run()
    assert not app.exception and '92일' in app.dataframe[0].value['오탐'].tolist()
    app.segmented_control(key='notice_funding_panel_fixture').set_value('공지 조합별').run()
    assert not app.exception and any('552,000,000원' in item.value for item in app.caption)
