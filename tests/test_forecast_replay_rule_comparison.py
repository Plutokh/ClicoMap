import csv
import io

import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_replay_rule_question import BACK_RULES, COMPARE_RULES, CONFIRM_RULES, OPTIONS, requested_rules
from clicomap.dashboard.forecast_replay_rule_view import csv_report
from clicomap.planning.forecast_decision import DEFAULT, replay_schedule
from clicomap.planning.forecast_replay_rule_comparison import compare, matching_scenarios
from portfolio_support import resources


QUESTION = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
            '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
            '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
            '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
            '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원')
FOLLOWUP = '점예측과 예측 상한을 적용하면 대응일과 비용이 어떻게 달라?'


def ask(state, text, **options):
    return respond(state, text, resources(), today='2026-11-09', **options)


def test_rule_comparison_classifies_cash_displacement_on_the_same_days():
    frame = pd.DataFrame(dict(date=pd.to_datetime(['2026-01-01', '2026-01-02']),
                              observed=[20, 50], previous=[20, 20], horizon=[1, 1], predicted=[20, 40], upper=[50, 60]))
    request = dict(budget_krw=1, daily_cost_krw=1, rules=['point', 'upper'], action='traffic')
    result = dict(request=request, scenarios=[], daily=[])
    for rule in request['rules']:
        stats, trace = replay_schedule(frame, DEFAULT, request, rule)
        ids = dict(model='archive', rule=rule)
        result['scenarios'].append(dict(**ids, **stats, label='보관 예보'))
        result['daily'].extend(dict(**ids, **row) for row in trace)
    pair, = matching_scenarios(result, request['rules'])
    delta = compare(result, pair)
    assert (delta['gained'], delta['lost'], delta['cash_missed']) == (0, 1, 1)
    assert delta['changes'][1]['after']['reason'] == 'budget'
    exported = list(csv.DictReader(io.StringIO(csv_report(pair, delta, '합성 사례').decode('utf-8-sig'))))
    assert [row['조치·사유'] for row in exported if row['날짜'] == '2026-01-02'] == ['대응', '남은 총예산 부족']
    result['daily'][-1]['latest_observation_date'] = '2025-12-30'
    with pytest.raises(ValueError, match='자료 시점'):
        compare(result, pair)


def test_rule_dialogue_keeps_existing_conditions_and_reuses_the_signed_pair(monkeypatch):
    first = ask(None, QUESTION)
    assert first['result'], first['clarification']
    original = first['result']['document']['policy_replay']['request']
    assert requested_rules(FOLLOWUP)['rules'] == ['point', 'upper']
    assert requested_rules(FOLLOWUP + ' 예산은 2억원') is None
    assert requested_rules('점예측과 예측 상한 비교') is None

    def no_provider(*args, **kwargs):
        raise AssertionError('The signed replay uses local calculation')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', no_provider)
    pick = ask(first, COMPARE_RULES, use_llm=True, config=object())
    assert pick['result'] == first['result'] and '어떤 두 경보' in pick['messages'][-1]['content']
    option = next(iter(OPTIONS))
    pending = ask(pick, option)
    assert pending['result'] == first['result'] and '아직 없습니다' in pending['messages'][-1]['content']
    expanded = ask(pending, CONFIRM_RULES, use_llm=True, config=object())
    assert expanded['result'], expanded['clarification']
    request = expanded['result']['document']['policy_replay']['request']
    assert request == {**original, 'rules': ['point', 'upper']}
    assert expanded['result']['document']['input_clock'] == first['result']['document']['input_clock']
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', no_provider)
    repeated = ask(expanded, FOLLOWUP, use_llm=True, config=object())
    assert repeated['result'] == expanded['result'] and repeated['revision'] == expanded['revision']
    returned = ask(repeated, BACK_RULES)
    assert returned['result'] == expanded['result'] and 'replay_choice' not in returned['forecast_context']


def test_rule_result_opens_directly_with_a_dedicated_csv(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (resources(), []))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=90).run()
    for text in (QUESTION, FOLLOWUP):
        app.chat_input(key='cw_message').set_value(text).run()
        assert not app.exception
    next(item for item in app.button if item.label=='같은 조건에서 두 기준 계산').click().run()
    assert not app.exception and any(item.value=='경보 기준 비교' for item in app.subheader)
    row = next(item.value for item in app.dataframe if '경보 기준' in item.value)
    assert row['경보 기준'].tolist() == ['점예측', '예측 상한']
    assert [item.label for item in app.get('download_button')]==['경보 비교 결과 저장']
