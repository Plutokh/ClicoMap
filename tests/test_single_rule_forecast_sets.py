import csv
from io import StringIO

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST, requested_budget, resolve
from clicomap.dashboard.forecast_policy_budget_view import forecast_scope_csv, same_budget_csv
from clicomap.planning.forecast_budget_review import forecast_set_rows, forecast_sets_at_budget
from portfolio_support import resources


OPERATING = ('충남 당진시에서 2025년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
             '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
             '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
             '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
             '분할 지급: 2025-01-01 2억원, 2025-03-01 3억원.')
SETS = '예보 조합 A는 Timestral·선형 회귀·최신 관측 유지, B는 비선형 회귀·선형 회귀로 비교해줘'


def test_single_rule_and_budget_clarifications_preserve_the_original_policy_and_groups(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    start = respond(None, OPERATING + ' 점예측과 예측 상한을 비교해줘.', inputs, today='2026-11-09')
    assert start['result'], start['clarification']
    assert 'replay_choice' not in start['forecast_context']
    frozen = start['result']
    replay = frozen['document']['policy_replay']
    assert replay['request']['rules'] == ['point', 'upper']

    def unexpected(*args, **kwargs):
        raise AssertionError('A saved-rule comparison must use the archived replay')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, question):
        state = respond(state, question, inputs, today='2026-11-09', use_llm=True, config=object())
        assert state['result'] == frozen and state['revision'] == start['revision']
        return state

    waiting = ask(start, SETS)
    assert '최소 며칠' in waiting['messages'][-1]['content']
    goal = '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?'
    ready = ask(ask(waiting, goal), CONFIRM_LAST)
    scope = ready['forecast_context']['replay_choice']
    assert scope['forecast_sets'] == [['timestral_pm', 'ridge_pm', 'persistence'], ['boosted_pm', 'ridge_pm']]
    assert scope['target'] == 5 and scope['max_ordinary'] == 12 and scope['confirm_last']
    assert resolve(replay, scope)[0] == 'forecast_rule'
    assert '어떤 경보 기준' in ready['messages'][-1]['content']
    absent = ask(ready, '예측 하한')
    assert '점예측 · 예측 상한' in absent['messages'][-1]['content']
    only = ask(absent, '점예측')
    assert '점예측 기준' in only['messages'][-1]['content']
    selected = only['forecast_context']['replay_choice']
    status, single = resolve(replay, selected)
    assert status == 'forecast_budgets'
    assert [row['rule'] for row in single['cases']] == ['point']
    plan = single['common'][0]
    assert plan['plan_id'] == 'joint'
    cases = forecast_set_rows(plan, selected['forecast_sets'])
    assert cases[0]['intervals'][0][0] == 200_000_000
    minima = list(csv.DictReader(StringIO(forecast_scope_csv(single, plan, cases, '당진').decode('utf-8-sig'))))
    assert {row['경보 기준'] for row in minima} == {'점예측'}
    assert {row['조정 지급일'] for row in minima} == {'2025-03-01'}

    need_amount = ask(only, '두 조합에 같은 예산을 적용해줘')
    assert '어느 금액으로' in need_amount['messages'][-1]['content']
    fixed = ask(need_amount, '3.2억')
    assert '점예측 기준' in fixed['messages'][-1]['content'] and '320,000,000원' in fixed['messages'][-1]['content']
    fixed_scope = fixed['forecast_context']['replay_choice']
    assert fixed_scope['rule'] == 'point' and fixed_scope['same_budget'] == {'amount': 320_000_000}
    budget, groups = forecast_sets_at_budget(single, plan, fixed_scope['forecast_sets'], fixed_scope['same_budget'])
    records = list(csv.DictReader(StringIO(same_budget_csv(single, plan, groups, budget, '당진').decode('utf-8-sig'))))
    assert len(records) == 5 and {row['경보 기준'] for row in records} == {'점예측'}
    assert [(row['group'], row['events'], row['feasible']) for row in groups] == [('A', 7, True), ('B', 4, False)]
    edited = ask(fixed, '평상시 대응 10일 이하로 바꿔줘')
    assert edited['forecast_context']['replay_choice'] == {**fixed_scope, 'max_ordinary': 10}
    assert '320,000,000원' in edited['messages'][-1]['content']


def test_explicit_single_rule_changes_scope_and_clears_a_stale_budget_only_when_named():
    state = dict(budget_goal=True, target=5, max_ordinary=12, budget_rules=['point', 'upper'],
                 confirm_last=True, rule=None, same_budget={'amount': 320_000_000}, budget_focus='same_budget')
    reply = requested_budget('그러면 예측 상한 기준으로 ' + SETS, state)
    assert reply['rule'] == 'upper' and reply['budget_rules'] == []
    assert 'same_budget' not in reply and reply['confirm_last']
    assert requested_budget('예측 상한 기준으로 예산 4억원으로 바꿔줘', state) is None
    assert requested_budget('점예측과 상한에서 서로 다른 결과를 알려줘', state) is None
    assert requested_budget('차량 운행제한 조합과 도로 살수 조합을 비교해줘', state) is None
