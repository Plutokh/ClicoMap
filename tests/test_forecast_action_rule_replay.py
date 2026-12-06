from copy import deepcopy

import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.planning.forecast_decision import DEFAULT, replay_portfolio
from clicomap.reporting.forecast_action_rule_replay import CUSTOM, budget_review, changed_dates, review
from portfolio_support import resources


OPENING = ('충남 당진시에서 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '전날 관측까지, 예산 5억원, Timestral 모형만. '
           '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준.')


def test_per_action_values_do_not_alter_priority_or_cash():
    frame = pd.DataFrame(dict(date=pd.date_range('2026-01-01', periods=2), horizon=[1, 1],
                              observed=[60, 60], previous=[32, 60], predicted=[34, 55], upper=[56, 60]))
    actions = [dict(action='traffic', daily_cost_krw=20, trigger=None),
               dict(action='water', daily_cost_krw=8, trigger=dict(threshold=55, operator='ge'))]
    mixed = {'traffic': 'point', 'water': 'upper'}
    stats, days = replay_portfolio(frame, DEFAULT, 20, 'upper', actions, 'parallel',
                                   action_rules=mixed, record_cash=True)
    assert (stats['events_served'], stats['spent_krw']) == (2, 16)
    assert [day['actions'] for day in days] == [{'traffic': 'rule', 'water': 'responded'},
                                               {'traffic': 'budget', 'water': 'responded'}]
    assert days[0]['action_forecasts'] == {'traffic': 34., 'water': 56.}
    assert days[1]['action_cash']['traffic']['available_krw'] == 12
    common, records = replay_portfolio(frame, DEFAULT, 20, 'upper', actions, 'parallel')
    assert (common['events_served'], common['spent_krw']) == (1, 20)
    assert 'action_forecasts' not in records[0] and records[0]['forecast'] == 56.

    alternate = frame.assign(predicted=[40, 54], upper=[54, 60])
    combined, voted = replay_portfolio(frame, DEFAULT, 20, 'upper', actions, 'exclusive',
                                      agreement=([alternate], 2), action_rules=mixed)
    assert [item['votes'] for item in voted] == [{'traffic': 1, 'water': 1}, {'traffic': 2, 'water': 2}]
    assert voted[1]['actions'] == {'traffic': 'responded', 'water': 'priority'}
    assert (combined['events_served'], combined['spent_krw']) == (1, 20)
    assert 'action_forecasts' not in voted[1] and 'forecast' not in voted[1]
    with pytest.raises(ValueError, match='각 조치의'):
        replay_portfolio(frame, DEFAULT, 20, 'upper', actions, 'parallel', action_rules={'traffic': 'upper'})


def test_archived_dangjin_action_rules_reconcile_with_the_staged_budget(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    entered = respond(None, OPENING, inputs, today='2026-11-09')
    assert entered['result'], entered['clarification']
    doc = entered['result']['document']
    assert doc['policy_replay']['request']['models'] == ['timestral_pm']
    frozen = deepcopy(doc)

    def unexpected(*args, **kwargs):
        raise AssertionError('The comparison uses sealed source rows')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    result = review(doc, models=['timestral_pm'], required=1, rules={'traffic': 'point', 'water': 'upper'})
    values = {key: tuple(value['stats'][metric] for metric in ('events_served', 'non_events_served', 'spent_krw'))
              for key, value in result['variants'].items()}
    assert values == {'point': (3, 3, 120_000_000), 'upper': (9, 17, 496_000_000), CUSTOM: (8, 5, 176_000_000)}
    budgets = budget_review(result, 5, 12)
    assert budgets['final_payment'] == '2026-03-01'
    assert [budgets['methods'][key]['intervals'] for key in ('point', 'upper', CUSTOM)] == [
        [], [], [(200_000_000, 500_000_000)]]
    shifts = changed_dates(result, 'upper')
    assert shifts and all(row['before'] != row['after'] for row in shifts)
    assert any(row['event'] for row in shifts)
    assert doc == frozen
