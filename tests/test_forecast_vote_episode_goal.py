import pandas as pd

from clicomap.planning.forecast_decision import DEFAULT, replay_portfolio
from clicomap.reporting.forecast_vote_budget import AGREEMENT, outcome_at_budget
from clicomap.reporting.forecast_vote_episode import minimum


def test_episode_budget_counts_same_episode_once_and_keeps_ordinary_days_separate():
    frame = pd.DataFrame(dict(date=pd.date_range('2026-01-01', periods=6), horizon=1,
                              observed=[10, 50, 50, 10, 50, 10], previous=[10, 10, 50, 50, 10, 50],
                              predicted=[5, 55, 55, 55, 55, 5]))
    actions = [dict(action='traffic', daily_cost_krw=4, trigger=None)]
    stats, daily = replay_portfolio(frame, DEFAULT, 18, 'point', actions, 'parallel')
    request = dict(actions=actions, allocation='parallel', budget_krw=18, rules=['point'])
    vote = dict(rule='point', plan_id='test', plan='검증', models=['persistence', 'ridge_pm'], required=2,
                budget=18, budget_request=request, stats=stats, daily=daily,
                baselines={'persistence': dict(label='최신 관측 유지', stats=stats, daily=daily)})
    doc = dict(decision=DEFAULT, region='test', daily=[])
    assert minimum(doc, vote, 'persistence', 'first', 2, 1)['cases'][AGREEMENT]['intervals'] == [(16, 18)]
    within = minimum(doc, vote, 'persistence', 'within_two', 2, 1)
    case = within['cases'][AGREEMENT]
    assert within['observed'] == 2 and case['intervals'] == [(16, 18)]
    assert (outcome_at_budget(case, 8).events, outcome_at_budget(case, 8).episodes) == (2, 1)
    assert minimum(doc, vote, 'persistence', 'continued', 1, 1)['cases'][AGREEMENT]['intervals'] == [(8, 18)]
    blocked = minimum(doc, vote, 'persistence', 'first', 2, 0)['cases'][AGREEMENT]
    assert blocked['intervals'] == [] and (blocked['best'][0], blocked['best'][1].episodes) == (4, 1)
