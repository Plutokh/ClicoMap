import csv
from io import StringIO

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST, requested_budget, resolve
from clicomap.dashboard.forecast_policy_budget_view import same_budget_csv
from clicomap.planning.forecast_budget_review import forecast_sets_at_budget
from portfolio_support import resources


QUESTION = ('충남 당진시에서 2025년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
            '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
            '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
            '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
            '분할 지급: 2025-01-01 2억원, 2025-03-01 3억원. '
            '점예측과 예측 상한 둘 다 고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
SETS = '예보 조합 A는 Timestral·선형 회귀·최신 관측 유지, B는 비선형 회귀·선형 회귀로 비교해줘'


@pytest.mark.parametrize(('question', 'expected'), [
    ('A 예산으로 B도 돼?', {'reference': 'A'}),
    ('A의 최소 예산으로 두 조합을 비교해줘', {'reference': 'A'}),
    ('B 최소 예산을 A에도 적용하면?', {'reference': 'B'}),
    ('그러면 B 예산에서도 A는 목표를 충족해?', {'reference': 'B'}),
    ('두 조합에 같은 예산을 적용해줘', {'reference': 'choose'}),
    ('현재 예산으로 두 조합을 비교해줘', {'reference': 'cap'}),
    ('359,999,999원이면 둘 다 돼?', {'amount': 359_999_999}),
    ('3억 2천만 원이면 두 조합 다 돼?', {'amount': 320_000_000}),
    ('3.2억이면 두 조합이 다 가능해?', {'amount': 320_000_000}),
    ('0.29억이면 두 조합을 비교해줘', {'amount': 29_000_000}),
    ('0.000000001억이면 두 조합을 비교해줘', {'invalid': True}),
    ('-1원이면 둘 다 돼?', {'invalid': True}),
])
def test_same_budget_question_preserves_targets_and_group_members(question, expected):
    scope = dict(budget_goal=True, budget_rules=['point', 'upper'], target=5, max_ordinary=12, confirm_last=True,
                 forecast_sets=[['ridge_pm'], ['timestral_pm']])
    assert requested_budget(question, scope) == {**scope, 'budget_focus': 'same_budget', 'same_budget': expected}
    assert requested_budget('예산을 4억원으로 바꿔줘', scope) is None
    assert requested_budget(question, {**scope, 'forecast_sets': []}) is None


def test_same_budget_checks_exact_outcomes_without_changing_saved_policy_or_payout(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))

    def ask(state, question, **options):
        return respond(state, question, inputs, today='2026-11-09', **options)

    entered = ask(None, QUESTION)
    assert entered['result'], entered['clarification']
    ready = ask(ask(entered, CONFIRM_LAST), SETS)
    frozen = ready['result']

    def unexpected(*args, **kwargs):
        raise AssertionError('Checking an existing policy comparison must use the archived record')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    pending = ask(ready, '같은 예산으로 보면?', use_llm=True, config=object())
    assert pending['result'] == frozen and '어느 금액으로 비교할까요?' in pending['messages'][-1]['content']
    assert pending['forecast_context']['replay_choice']['same_budget'] == {'reference': 'choose'}
    assert ask(pending, '3.2억')['forecast_context']['replay_choice']['same_budget'] == {'amount': 320_000_000}
    answer = ask(pending, 'A의 최소 예산', use_llm=True, config=object())
    assert answer['result'] == frozen and answer['revision'] == ready['revision']
    assert '같은 예산 300,000,000원' in answer['messages'][-1]['content']
    assert 'A 조합은 목표를 충족합니다' in answer['messages'][-1]['content']
    assert 'B 조합은' in answer['messages'][-1]['content']
    scope = answer['forecast_context']['replay_choice']
    assert scope['same_budget'] == {'reference': 'A'}
    status, comparison = resolve(frozen['document']['policy_replay'], scope)
    assert status == 'rule_budgets'
    plan = comparison['common'][0]
    assert plan['plan_id'] == 'joint'
    budget, groups = forecast_sets_at_budget(comparison, plan, scope['forecast_sets'], scope['same_budget'])
    assert budget == 300_000_000
    assert [(row['group'], row['feasible'], len(row['records'])) for row in groups] == [
        ('A', True, 6), ('B', False, 4)]
    assert [(row['events'], row['ordinary']) for row in groups] == [(5, 10), (4, 12)]
    csv_rows = list(csv.DictReader(StringIO(same_budget_csv(comparison, plan, groups, budget, '검사').decode('utf-8-sig'))))
    assert len(csv_rows) == 10
    assert {row['같은 예산(원)'] for row in csv_rows} == {'300000000'}
    assert {row['조정 지급일'] for row in csv_rows} == {'2025-03-01'}
    assert {row['목표 판정'] for row in csv_rows if row['예보 조합'] == 'A'} == {'충족'}
    assert all(int(row['집행액(원)']) <= budget for row in csv_rows)
    for amount, expected in [(320_000_000, True), (359_999_999, True), (360_000_000, False)]:
        _, at_amount = forecast_sets_at_budget(comparison, plan, scope['forecast_sets'], {'amount': amount})
        assert at_amount[0]['feasible'] == expected
    for amount in (199_999_999, 500_000_001):
        with pytest.raises(ValueError, match='200,000,000원부터 500,000,000원'):
            forecast_sets_at_budget(comparison, plan, scope['forecast_sets'], {'amount': amount})
    missing = ask(answer, 'B 최소 예산을 A에도 적용하면?')
    assert missing['result'] == frozen and 'B 조합의 최소 예산이 현재 검토 범위에는 없습니다' in missing['messages'][-1]['content']
