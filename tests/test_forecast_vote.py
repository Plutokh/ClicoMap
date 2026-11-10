import csv
from copy import deepcopy
from io import StringIO

import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_vote_question import BACK, requested, resolve
from clicomap.dashboard.forecast_vote_view import dates_csv, summary_csv
from clicomap.planning.forecast_decision import DEFAULT, replay_portfolio
from clicomap.reporting.forecast_vote_replay import differences
from portfolio_support import resources


OPERATING = ('충남 당진시에서 2025년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
             '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
             '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
             '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
             '분할 지급: 2025-01-01 2억원, 2025-03-01 3억원.')
VOTE = '예보 4개 중 2개 이상이 경보를 내면 대응해줘'


def ask(state, question, **options):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    return respond(state, question, inputs, today='2026-11-09', **options)


def test_action_specific_votes_work_with_opposite_thresholds_and_delayed_payment():
    dates = pd.date_range('2026-01-01', periods=3)

    def frame(values):
        return pd.DataFrame(dict(date=dates, horizon=1, observed=[45, 30, 45], previous=[25, 45, 30],
                                 predicted=values))

    lead = frame([35, 20, 55])
    others = [frame([50, 30, 15]), frame([20, 25, 25])]
    actions = [dict(action='traffic', daily_cost_krw=20, trigger=dict(threshold=35, operator='ge')),
               dict(action='water', daily_cost_krw=8, trigger=dict(threshold=25, operator='le'))]
    releases = [dict(date='2026-01-01', amount_krw=10, account='shared'),
                dict(date='2026-01-03', amount_krw=20, account='shared')]
    stats, ledger = replay_portfolio(lead, DEFAULT, 30, 'point', actions, 'parallel',
                                    releases=releases, agreement=(others, 2))
    assert [(day['votes']['traffic'], day['votes']['water']) for day in ledger] == [(2, 1), (0, 2), (1, 2)]
    assert [day['reason'] for day in ledger] == ['release', 'responded', 'responded']
    assert (stats['events_served'], stats['non_events_served'], stats['spent_krw']) == (1, 1, 16)
    assert all('forecast' not in row for row in ledger)
    others[0].loc[0, 'observed'] = 46
    with pytest.raises(ValueError, match='같은 날짜·관측값'):
        replay_portfolio(lead, DEFAULT, 30, 'point', actions, 'parallel', releases=releases, agreement=(others, 2))


def test_follow_up_confirms_rule_and_pool_then_keeps_saved_policy_and_reports(monkeypatch):
    start = ask(None, OPERATING + ' 점예측과 예측 상한을 비교해줘.')
    assert start['result'], start['clarification']
    frozen = deepcopy(start['result'])
    request = frozen['document']['policy_replay']['request']

    def unavailable(*args, **kwargs):
        raise AssertionError('Agreement must use the sealed inputs and local calculation')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unavailable)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unavailable)
    waiting = ask(start, VOTE, use_llm=True, config=object())
    assert '어느 경보 기준' in waiting['messages'][-1]['content']
    bad_pool = ask(waiting, '예보 5개 중 2개 이상이 경보를 내면 대응해줘')
    selected = ask(bad_pool, '예측 상한')
    assert '요청한 예보는 5개이고 저장된 예보는 4개' in selected['messages'][-1]['content']
    confirmed = ask(selected, '저장된 예보 모두 사용', use_llm=True, config=object())
    assert confirmed['result'] == frozen and confirmed['revision'] == start['revision']
    assert '4개 중 2개 이상' in confirmed['messages'][-1]['content']
    scope = confirmed['forecast_context']['replay_choice']
    status, result, _ = resolve(frozen['document'], scope)
    assert status == 'result'
    assert (result['required'], result['rule'], result['budget'], len(result['daily'])) == (2, 'upper', 500_000_000, 120)
    assert result['daily'][0]['released_today_krw'] == request['releases'][0]['amount_krw']
    assert all(set(row['votes']) == {'traffic', 'water'} for row in result['daily'])
    stats = list(csv.DictReader(StringIO(summary_csv(result, '당진').decode('utf-8-sig'))))
    assert len(stats) == 5 and {row['경보 기준'] for row in stats} == {'예측 상한'}
    assert stats[0]['가정 집행액(원)'] == str(result['stats']['spent_krw'])
    rows = differences(result, 'persistence')
    for day in result['baselines']['persistence']['daily']:
        day['actions'] = dict(reversed(tuple(day['actions'].items())))
    assert differences(result, 'persistence') == rows
    saved = list(csv.DictReader(StringIO(dates_csv(result, 'persistence', rows, '당진').decode('utf-8-sig'))))
    assert len(saved) == len(rows) and all('차량 운행제한' in row['조치별 동의 예보 수'] for row in saved)
    assert ask(confirmed, BACK)['result'] == frozen

    focused = ask(confirmed, '합의 방식의 첫날과 이틀 안 대응은 어땠어?', use_llm=True, config=object())
    selected = focused['forecast_context']['replay_choice']
    assert selected['vote_episode'] and selected['required'] == 2 and selected['rule'] == 'upper'
    assert '같은 예산 500,000,000원' in focused['messages'][-1]['content']
    assert '첫날 대응' in focused['messages'][-1]['content'] and '이틀 안 대응' in focused['messages'][-1]['content']
    assert focused['result'] == frozen and focused['revision'] == start['revision']

    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.forecast_vote_view import render\n'
                              'render(st.session_state.doc, st.session_state.choice, "seal", "당진")', default_timeout=60)
    app.session_state['doc'], app.session_state['choice'] = frozen['document'], selected
    app.run()
    assert not app.exception and app.segmented_control[0].value == '고농도 흐름'
    assert list(app.dataframe[0].value.columns) == ['예보·변경안', '첫날 대응', '이틀 안 대응', '지속일 대응']
    assert [row.label for row in app.get('download_button')] == ['고농도 날짜 근거 CSV']


def test_initial_question_preserves_agreement_across_policy_confirmation():
    start = ask(None, OPERATING.replace('전날 관측까지, ', '') + ' 점예측 기준. ' + VOTE)
    assert not start['result'] and '전날 관측' in start['clarification']['prompt']
    assert start['forecast_context']['replay_vote_draft']['required'] == 2
    resumed = ask(start, '전날 관측까지 사용할게')
    assert resumed['result'], resumed['clarification']
    assert resumed['forecast_context']['replay_choice']['required'] == 2
    assert '4개 중 2개 이상' in resumed['messages'][-1]['content']


def test_unavailable_forecast_and_mixed_request_do_not_silently_change_the_vote_or_budget():
    explicit = requested('Timestral·알 수 없는 예보 중 2개 이상이 경보를 내면 대응해줘')
    assert explicit['models'] == ['timestral_pm'] and explicit['unknown'] == ['알 수 없는 예보']
    assert requested('예보 4개 중 2개가 경보를 내면 대응하고 예산은 3억으로 바꿔줘')['recheck']
    assert requested('예보 네 개 가운데 두 개가 발동 기준을 만족할 때만 대응해줘')['required'] == 2
    assert requested('도로 살수 조합과 차량 운행제한 조합을 비교해줘') is None
