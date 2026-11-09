import csv
import io

import pandas as pd

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.assistant.forecast_replay_rule_question import CONFIRM_RULES
from clicomap.dashboard.forecast_policy_budget_view import diagnostic_csv
from clicomap.planning.forecast_budget_review import compare_rules
from clicomap.planning.forecast_decision import DEFAULT, replay_portfolio
from portfolio_support import resources


RULES = ['point', 'upper']


def sample(releases=None):
    frame = pd.DataFrame(dict(date=pd.date_range('2026-01-01', periods=8), horizon=1, previous=30,
                              observed=[20, 50, 20, 50, 50, 20, 20, 50],
                              predicted=[60, 20, 20, 40, 20, 20, 40, 60], upper=[60, 20, 20, 40, 40, 60, 40, 60]))
    actions = [dict(action='traffic', daily_cost_krw=5, trigger=None),
               dict(action='water', daily_cost_krw=2, trigger=dict(threshold=55, operator='gt'))]
    request = dict(budget_krw=30, actions=actions, allocation='parallel', rules=RULES)
    if releases:
        request['releases'] = releases
    result = dict(request=request, scenarios=[], daily=[])
    for rule in RULES:
        stats, trace = replay_portfolio(frame, DEFAULT, 30, rule, actions, 'parallel', releases=releases)
        ids = dict(model='archive', rule=rule, plan_id='joint')
        result['scenarios'].append(dict(**ids, **stats, label='보관 예보', plan='조합'))
        result['daily'].extend(dict(**ids, **row) for row in trace)
    return result


def test_reports_incompatible_budgets_and_keeps_one_bound_at_a_time():
    result = compare_rules(sample(), RULES, 2, 1)
    plan, = result['common']
    info = plan['tradeoff']
    assert not plan['intervals'] and info['different_budgets']
    assert [case['rows'][0]['intervals'] for case in result['cases']] == [[(14, 16)], [(17, 18)]]
    assert all(not item['reasons'] for item in info['by_forecast'])
    assert info['with_ordinary'] == (1, 12) and info['with_high'] == (2, 16)
    rows = list(csv.DictReader(io.StringIO(diagnostic_csv(result, plan, '합성 사례').decode('utf-8-sig'))))
    common = rows[0]
    assert common['목표 판단'] == '가능 예산이 서로 겹치지 않음'
    assert common['상한 유지 예산(원)'] == '12' and common['목표 유지 예산(원)'] == '16'
    assert all(row['목표 판단'] == '목표 충족 예산 있음' for row in rows[1:])


def test_reports_individual_high_shortfall_tradeoff_and_fixed_payout_conflict():
    too_high = compare_rules(sample(), RULES, 4, 1)['common'][0]['tradeoff']
    assert not too_high['different_budgets']
    assert [row['highest'] for row in too_high['by_forecast']] == [2, 3]
    assert all('high_days' in row['reasons'] and row['with_high'] is None for row in too_high['by_forecast'])
    conflict = compare_rules(sample(), RULES, 2, 0)['common'][0]['tradeoff']
    assert all(row['reasons'] == ['day_tradeoff'] for row in conflict['by_forecast'])
    releases = [dict(date='2026-01-01', amount_krw=7, account='shared'), dict(date='2026-01-02', amount_krw=23, account='shared')]
    fixed = compare_rules(sample(releases), RULES, 2, 0)['common'][0]['tradeoff']
    assert fixed['with_ordinary'] is None and fixed['lowest'] == 1
    assert all(row['reasons'] == ['ordinary_days'] for row in fixed['by_forecast'])


def test_conversation_explains_real_budget_and_reuses_signed_replay(monkeypatch):
    def ask(state, text, **options):
        return respond(state, text, resources(), today='2026-11-09', **options)

    state = ask(None, '울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
                '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
                '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
                '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
                '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원')
    state = ask(state, '점예측과 예측 상한에서 모두 고농도일 2일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
    state = ask(ask(state, CONFIRM_LAST), CONFIRM_RULES)
    frozen = state['result']

    def unexpected(*args, **kwargs):
        raise AssertionError('Explanation must reuse the local signed calculation')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    for phrase, focus, expected in (
        ('왜 공통으로 가능한 예산이 없어?', 'why', '고농도일에 최대 1일'),
        ('평상시 대응 상한을 유지하면 고농도일에 최대 며칠 대응할 수 있어?', 'high', '고농도일에 최대 1일'),
        ('고농도일 목표를 유지하려면 평상시 대응을 며칠까지 허용해야 해?', 'ordinary', '상한을 풀어도'),
    ):
        state = ask(state, phrase, use_llm=True, config=object())
        assert state['result'] == frozen and expected in state['messages'][-1]['content']
        assert state['forecast_context']['replay_choice']['budget_focus'] == focus
    refined = ask(state, '평상시 대응 8일 이하로 바꿔줘')
    scope = refined['forecast_context']['replay_choice']
    assert scope['max_ordinary'] == 8 and not scope['budget_focus'] and refined['result'] == frozen
