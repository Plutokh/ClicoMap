import csv
import io

import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import BACK, COMPARE_RULE_BUDGETS, CONFIRM_LAST, requested_budget
from clicomap.assistant.forecast_replay_rule_question import CONFIRM_RULES
from clicomap.dashboard.forecast_policy_budget_view import rule_budget_csv
from clicomap.planning.forecast_budget_review import compare_rules, review
from clicomap.planning.forecast_decision import DEFAULT, replay_portfolio
from portfolio_support import resources


QUESTION = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
            '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
            '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
            '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
            '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원')
TARGET = '점예측과 예측 상한에서 모두 고농도일 2일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?'
RULES = ['point', 'upper']


def test_shared_budget_uses_exact_intersection_of_disjoint_eligible_ranges():
    frame = pd.DataFrame(dict(date=pd.date_range('2026-01-01', periods=8), horizon=1, previous=30,
                              observed=[50, 50, 20, 20, 20, 50, 50, 20],
                              predicted=[20, 60, 40, 20, 20, 20, 60, 20], upper=[40, 60, 60, 40, 40, 40, 60, 40]))
    actions = [dict(action='traffic', daily_cost_krw=5, trigger=None),
               dict(action='water', daily_cost_krw=2, trigger=dict(threshold=55, operator='gt'))]
    request = dict(budget_krw=30, actions=actions, allocation='parallel', rules=RULES)
    replay = dict(request=request, scenarios=[], daily=[])
    for rule in RULES:
        stats, trace = replay_portfolio(frame, DEFAULT, 30, rule, actions, 'parallel')
        ids = dict(model='archive', rule=rule, plan_id='joint')
        replay['scenarios'].append(dict(**ids, **stats, label='보관 예보', plan='조합'))
        replay['daily'].extend(dict(**ids, **row) for row in trace)
    result = compare_rules(replay, RULES, 2, 1)
    assert [case['rows'][0]['first_budget'] for case in result['cases']] == [4, 7]
    assert result['common'][0]['intervals'] == [(9, 11), (14, 23)]
    rows = list(csv.DictReader(io.StringIO(rule_budget_csv(result, '합성 사례').decode('utf-8-sig'))))
    common = [row for row in rows if row['경보 기준']=='점예측 및 예측 상한']
    assert [(row['예산 시작(원)'], row['예산 끝(원)']) for row in common] == [('9', '11'), ('14', '23')]
    replay['daily'][-1]['observed'] += 1
    with pytest.raises(ValueError, match='관측 농도'):
        compare_rules(replay, RULES, 2, 1)


def test_total_budget_search_keeps_the_daily_cap_when_replaying_cheaper_options():
    frame = pd.DataFrame(dict(date=pd.date_range('2026-01-01', periods=4), horizon=1, previous=30,
                              observed=[20, 50, 50, 50], predicted=[40, 60, 60, 40]))
    actions = [dict(action='traffic', daily_cost_krw=5, trigger=None),
               dict(action='water', daily_cost_krw=2, trigger=dict(threshold=55, operator='gt'))]
    request = dict(budget_krw=20, per_alert_budget_krw=5, actions=actions, allocation='parallel', rules=['point'])
    stats, trace = replay_portfolio(frame, DEFAULT, 20, 'point', actions, 'parallel', per_alert_budget_krw=5)
    ids = dict(model='archive', rule='point', plan_id='joint')
    replay = dict(request=request, scenarios=[dict(**ids, **stats, label='예보', plan='조합')],
                  daily=[dict(**ids, **row) for row in trace])
    exact = review(replay, 'point', 2)['rows'][0]['intervals']
    brute_force = []
    for budget in range(request['budget_krw']+1):
        result, _ = replay_portfolio(frame, DEFAULT, budget, 'point', actions, 'parallel', per_alert_budget_krw=5)
        if result['events_served'] >= 2:
            brute_force.append(budget)
    assert brute_force == [budget for start, end in exact for budget in range(start, end+1)]
    assert exact == [(4, 4), (9, 9), (12, 20)]


def test_rule_budget_dialogue_reconfirms_once_and_retains_dates_and_cap(monkeypatch):
    def ask(state, text):
        return respond(state, text, resources(), today='2026-11-09')

    assert requested_budget(TARGET, None)['budget_rules'] == RULES
    first = ask(None, QUESTION)
    pending = ask(first, TARGET)
    assert '마지막 지급액만' in pending['messages'][-1]['content']
    accepted = ask(pending, CONFIRM_LAST)
    assert '두 기준을 계산할까요' in accepted['messages'][-1]['content']
    expanded = ask(accepted, CONFIRM_RULES)
    assert '어느 기준' in expanded['messages'][-1]['content']
    replay = expanded['result']['document']['policy_replay']
    assert replay['request'] == {**first['result']['document']['policy_replay']['request'], 'rules': RULES}

    def no_provider(*args, **kwargs):
        raise AssertionError('Changing the budget target must reuse the signed replay')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', no_provider)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', no_provider)
    refined = ask(expanded, '평상시 대응 8일 이하로 바꿔줘')
    scope = refined['forecast_context']['replay_choice']
    assert scope['max_ordinary'] == 8 and scope['budget_rules'] == RULES and scope['confirm_last']
    assert refined['result'] == expanded['result'] and refined['revision'] == expanded['revision']
    back = ask(refined, BACK)
    previous = back['forecast_context']['replay_choice']
    assert previous['rule_comparison'] and previous['rules'] == RULES
    repeated = ask(back, COMPARE_RULE_BUDGETS)
    scope = repeated['forecast_context']['replay_choice']
    assert scope['target'] == 2 and scope['max_ordinary'] == 8 and scope['confirm_last']
    assert repeated['result'] == expanded['result'] and repeated['revision'] == expanded['revision']
    empty = requested_budget(COMPARE_RULE_BUDGETS, dict(rule_comparison=True, rules=RULES))
    assert empty['target'] is None
    assert requested_budget('2일 이상, 평상시 최대 12일', empty)['target'] == 2
