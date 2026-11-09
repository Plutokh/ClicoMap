import csv
from copy import deepcopy
from io import StringIO

import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.assistant.forecast_vote_question import resolve
from clicomap.assistant.forecast_vote_trace_question import BACK, requested
from clicomap.dashboard.forecast_vote_budget_trace_view import trace_csv
from clicomap.planning.forecast_decision import DEFAULT, replay_portfolio
from clicomap.reporting.forecast_vote_budget import AGREEMENT
from clicomap.reporting.forecast_vote_budget_trace import adjusted_releases, financial_losses
from portfolio_support import resources


OPENING = ('충남 당진시에서 2025년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
           '분할 지급: 2025-01-01 2억원, 2025-03-01 3억원. 예측 상한 기준. '
           '예보 4개 중 2개 이상이 경보를 내면 대응해줘')


def test_adjustment_preserves_earlier_and_dedicated_cash_and_keeps_a_zero_staged_budget():
    request = {'budget_krw': 14, 'funding': {'top_up': 'shared', 'reserves_krw': {'water': 2}}, 'releases': [
        {'date': '2026-01-01', 'account': 'shared', 'amount_krw': 1},
        {'date': '2026-01-02', 'account': 'shared', 'amount_krw': 11},
        {'date': '2026-01-03', 'account': 'water', 'amount_krw': 2},
    ]}
    frozen = deepcopy(request)
    assert adjusted_releases(request, 9) == [
        request['releases'][0], {**request['releases'][1], 'amount_krw': 6}, request['releases'][2]]
    assert adjusted_releases(request, 3) == [request['releases'][0], request['releases'][2]]
    assert request == frozen
    assert adjusted_releases({'budget_krw': 11}, 0) is None
    assert adjusted_releases({'budget_krw': 11, 'releases': [request['releases'][1]]}, 0) == []
    with pytest.raises(ValueError, match='3원부터 14원'):
        adjusted_releases(request, 2)


@pytest.mark.parametrize(('top_up', 'shared', 'available'), [('shared', 1, 3), ('dedicated', 0, 2)])
def test_action_cash_uses_the_balance_after_the_previous_same_day_action(top_up, shared, available):
    frame = pd.DataFrame([dict(date=pd.Timestamp('2026-01-01'), horizon=1, observed=61, previous=49, predicted=60)])
    actions = [dict(action='traffic', daily_cost_krw=7, trigger=None),
               dict(action='water', daily_cost_krw=5, trigger=None)]
    funding = dict(reserves_krw={'water': 2}, top_up=top_up)
    _, rows = replay_portfolio(frame, DEFAULT, 10, 'point', actions, 'parallel',
                               funding=funding, record_cash=True)
    assert rows[0]['actions'] == {'traffic': 'responded', 'water': 'budget'}
    assert rows[0]['action_cash'] == {
        'traffic': dict(cost_krw=7, available_krw=8, shared_krw=8, dedicated_krw=0),
        'water': dict(cost_krw=5, available_krw=available, shared_krw=shared, dedicated_krw=2),
    }
    _, without_cash = replay_portfolio(frame, DEFAULT, 10, 'point', actions, 'parallel', funding=funding)
    assert 'action_cash' not in without_cash[0]


@pytest.mark.parametrize(('question', 'prior', 'basis', 'method', 'amounts'), [
    ('2억 8,400만 원과 2억 8,800만 원을 날짜별로 비교해줘', {}, 'pair', AGREEMENT, [284_000_000, 288_000_000]),
    ('단독 예보에서 2.84억과 2.88억을 일별로 보여줘', {}, 'pair', 'single', [284_000_000, 288_000_000]),
    ('2.84억과 2.88억', {'trace': {'basis': 'choose', 'method': 'single'}}, 'pair', 'single', [284_000_000, 288_000_000]),
    ('예산을 늘렸는데 왜 대응이 줄었어?', {}, 'choose', AGREEMENT, None),
    ('왜 고농도일 대응이 줄었어?', {'mode': 'fixed', 'amount': {'amount': 288_000_000}}, 'prior', AGREEMENT, None),
])
def test_natural_budget_dates_questions(question, prior, basis, method, amounts):
    result = requested(question, prior)
    assert (result['basis'], result['method'], result.get('amounts')) == (basis, method, amounts)
    assert requested('예산을 3억원으로 바꿔줘', prior) is None


def test_budget_boundary_evidence_keeps_plan_and_explains_the_observed_lost_day(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))

    def ask(state, question, **options):
        return respond(state, question, inputs, today='2026-11-09', **options)

    entered = ask(None, OPENING)
    assert entered['result'], entered['clarification']
    frozen = deepcopy(entered['result'])

    def unexpected(*args, **kwargs):
        raise AssertionError('Budget date evidence uses the already saved forecasts')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    pending = ask(entered, '2억 8,400만 원과 2억 8,800만 원을 날짜별로 비교해줘', use_llm=True, config=object())
    assert '마지막 지급액만 조정' in pending['messages'][-1]['content']
    compared = ask(pending, CONFIRM_LAST)
    assert compared['result'] == frozen and compared['revision'] == entered['revision']
    scope = compared['forecast_context']['replay_choice']
    status, result, _ = resolve(frozen['document'], scope)
    assert status == 'budget'
    trace = result['trace']
    assert trace['amounts'] == [284_000_000, 288_000_000] and trace['method'] == AGREEMENT
    assert (trace['old']['events_served'], trace['new']['events_served']) == (5, 4)
    assert trace['fixed'] == 200_000_000 and trace['final_payment'] == '2025-03-01'
    assert trace['rows'][0]['before']['released_today_krw'] == trace['rows'][0]['after']['released_today_krw'] == 200_000_000
    assert [row['date'] for row in trace['losses']] == ['2025-03-22', '2025-03-23'] and len(trace['gains']) == 1
    findings = financial_losses(trace)
    assert len(findings) == 2
    loss, action, earlier = findings[0]
    assert earlier['date'] < loss['date'] and earlier['after']['spent_krw'] > earlier['before']['spent_krw']
    assert loss['after']['action_cash'][action]['available_krw'] < loss['after']['action_cash'][action]['cost_krw']
    answer = compared['messages'][-1]['content']
    assert loss['date'] in answer and earlier['date'] in answer
    rows = list(csv.DictReader(StringIO(trace_csv(trace, '당진').decode('utf-8-sig'))))
    assert len(rows) == 240
    assert {row['조정 지급일'] for row in rows} == {'2025-03-01'}
    assert {row['이전 예산(원)'] for row in rows} == {'284000000'}
    assert {row['비교 예산(원)'] for row in rows} == {'288000000'}
    followup = ask(compared, '3억 2천만 원으로 비교해줘')
    assert 'trace' not in followup['forecast_context']['replay_choice']['vote_budget']
    lower = ask(followup, '2억 8,800만 원으로 비교해줘')
    explained = ask(lower, '예산을 늘렸는데 왜 대응이 줄었어?')
    assert '284,000,000원과 288,000,000원' in explained['messages'][-1]['content']
    returned = ask(compared, BACK)
    assert 'trace' not in returned['forecast_context']['replay_choice']['vote_budget']
