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
           '이틀 전 관측까지, 예산 5억원, Timestral과 최신 관측 유지 모형 비교. '
           '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준.')
SOURCES = {'traffic': 'persistence', 'water': 'timestral_pm'}
FIELDS = dict.fromkeys(SOURCES, 'upper')


def setup_case():
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    state = respond(None, OPENING, inputs, today='2026-11-09')
    assert state['result'], state['clarification']
    return state, inputs


def test_selected_source_is_scoped_by_action_and_must_use_the_same_asof():
    lead = pd.DataFrame(dict(date=pd.date_range('2026-01-01', periods=2), horizon=[1, 1],
                             observed=[60, 70], previous=[32, 60], predicted=[34, 55], upper=[56, 60]))
    water = lead.assign(upper=[70, 50]).iloc[::-1]
    actions = [dict(action='traffic', daily_cost_krw=20, trigger=None),
               dict(action='water', daily_cost_krw=8, trigger=dict(threshold=55, operator='ge'))]
    stats, rows = replay_portfolio(lead, DEFAULT, 28, 'point', actions, 'parallel',
        action_rules={'traffic': 'point', 'water': 'upper'}, action_frames={'traffic': lead, 'water': water})
    assert stats['events_served'] == 2 and stats['spent_krw'] == 28
    assert rows[0]['action_forecasts'] == {'traffic': 34., 'water': 70.}
    assert rows[1]['action_forecasts'] == {'traffic': 55., 'water': 50.}
    with pytest.raises(ValueError, match='같은 날짜·관측값·자료 시점'):
        replay_portfolio(lead, DEFAULT, 28, 'point', actions, 'parallel',
                         action_frames={'traffic': lead, 'water': water.assign(horizon=2)})
    with pytest.raises(ValueError, match='하나를 사용'):
        replay_portfolio(lead, DEFAULT, 28, 'point', actions, 'parallel', agreement=([water], 2),
                         action_frames={'traffic': lead, 'water': water})


def test_dangjin_distinct_models_reproduce_archive_budgets_and_compute_reuse():
    state, _ = setup_case()
    doc = state['result']['document']
    frozen = deepcopy(doc)
    assert doc['input_clock']['horizon'] == 2
    result = review(doc, models=list(SOURCES.values()), required=1, rules=FIELDS, action_models=SOURCES)
    assert {key: row['stats']['events_served'] for key, row in result['variants'].items()} == {
        'persistence': 9, 'timestral_pm': 6, CUSTOM: 10,
    }
    assert result['variants'][CUSTOM]['stats']['spent_krw'] == 500_000_000
    evidence = result['variants'][CUSTOM]['threshold_evidence']
    assert evidence['traffic']['model'] == 'persistence' and evidence['water']['model'] == 'timestral_pm'
    assert sum(evidence['water'][name] for name in ('high', 'ordinary')) == 34
    assert result['variants'][CUSTOM]['compute_ms'] == pytest.approx(sum(
        result['variants'][model]['compute_ms'] for model in SOURCES.values()))
    possible = budget_review(result, 5, 12)['methods']
    assert possible[CUSTOM]['intervals'][0] == (272_000_000, 275_999_999)
    assert possible['persistence']['intervals'][0][0] == 304_000_000
    assert not possible['timestral_pm']['intervals']
    assert changed_dates(result, 'persistence')
    assert doc == frozen
