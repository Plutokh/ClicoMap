import csv
from copy import deepcopy
from io import StringIO
from types import SimpleNamespace

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST, requested_budget, resolve
from clicomap.dashboard import forecast_policy_budget_view as view
from clicomap.planning.forecast_budget_review import forecast_budget_plan, forecast_sets_at_budget
from portfolio_support import resources


QUESTION = ('충남 당진시에서 2025년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
            '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
            '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
            '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
            '분할 지급: 2025-01-01 2억원, 2025-03-01 3억원. '
            '점예측과 예측 상한 둘 다 고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?')
SETS = '예보 조합 A는 Timestral·선형 회귀·최신 관측 유지, B는 비선형 회귀·선형 회귀로 비교해줘'


def review_scope():
    return dict(budget_goal=True, target=5, max_ordinary=12, budget_focus='same_budget', confirm_last=True,
                forecast_sets=[['ridge_pm'], ['boosted_pm']], same_budget={'amount': 320_000_000})


@pytest.mark.parametrize(('question', 'expected'), [
    ('왜 B가 목표를 못 맞췄어?', 'B'),
    ('B 조합이 왜 목표를 못 맞췄나요?', 'B'),
    ('그러면 A는 왜 안 됐어요?', 'A'),
    ('왜 목표를 못 맞췄어?', 'ALL'),
    ('B 조합 판정 근거를 보여줘', 'B'),
    ('예보별 결과를 확인해줘', 'ALL'),
])
def test_why_questions_keep_the_exact_budget_and_policy_fields(question, expected):
    scope = review_scope()
    assert requested_budget(question, scope) == {**scope, 'same_budget_detail': expected}
    assert requested_budget(question, {**scope, 'budget_focus': 'forecast_sets'}) is None
    assert requested_budget('왜 B가 못 맞췄는지 예산 4억으로 바꿔서 알려줘', scope) is None


def test_picked_ui_budget_and_plan_are_used_by_chat_without_editing_the_saved_result(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))

    def ask(state, text, **options):
        return respond(state, text, inputs, today='2026-11-09', **options)

    state = ask(ask(ask(None, QUESTION), CONFIRM_LAST), SETS)
    state = ask(state, 'A 예산으로 B도 돼?')
    frozen = deepcopy(state['result'])
    success = ask(state, 'A 조합 판정 근거를 보여줘')
    assert '고농도일 최소 5일, 평상시 최대 10일 대응으로 목표를 충족' in success['messages'][-1]['content']
    scope = state['forecast_context']['replay_choice']
    seal = frozen['seal']
    session = {'cw_state': state, 'view-budget': '질문에서 지정한 예산'}
    monkeypatch.setattr(view, 'st', SimpleNamespace(session_state=session))
    view._remember_forecast_selection('stale-id', 'view-budget', {'질문에서 지정한 예산': {'amount': 360_000_000}})
    assert state['forecast_context']['replay_choice'] == scope
    view._remember_forecast_selection(view._budget_identity(seal, scope), 'view-budget',
                                      {'질문에서 지정한 예산': {'amount': 360_000_000}})

    def unexpected(*args, **kwargs):
        raise AssertionError('Budget evidence uses the saved calculation')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', unexpected)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    why = ask(state, '왜 B가 목표를 못 맞췄어?', use_llm=True, config=object())
    explanation = why['messages'][-1]['content']
    assert '360,000,000원' in explanation
    assert '비선형 회귀' in explanation and '점예측' in explanation
    assert '고농도일 4일' in explanation and '1일 부족' in explanation
    assert '평상시 13일' in explanation and '1일 초과' in explanation
    assert why['result'] == frozen and why['revision'] == state['revision']
    detail = why['forecast_context']['replay_choice']
    assert detail['same_budget_detail'] == 'B'
    status, compared = resolve(frozen['document']['policy_replay'], detail)
    assert status == 'rule_budgets'
    plan = forecast_budget_plan(compared, detail.get('budget_plan'))
    budget, groups = forecast_sets_at_budget(compared, plan, detail['forecast_sets'], detail['same_budget'])
    csv_rows = list(csv.DictReader(StringIO(view.same_budget_csv(compared, plan, groups, budget, '당진').decode('utf-8-sig'))))
    assert any(row['예보 조합'] == 'B' and row['고농도 부족일'] == '1' for row in csv_rows)
    assert any(row['예보 조합'] == 'B' and row['평상시 초과일'] == '1' for row in csv_rows)

    session.update(cw_state=why, **{'view-plan': 'water'})
    view._remember_forecast_selection(view._budget_identity(seal, detail), 'view-plan')
    water = ask(why, 'B 조합 판정 근거를 보여줘')
    assert '도로 살수 단독' in water['messages'][-1]['content']
    assert '360,000,000원' in water['messages'][-1]['content'] and water['result'] == frozen
    changed = ask(water, '3.2억원이면 둘 다 돼?')
    changed_scope = changed['forecast_context']['replay_choice']
    assert 'same_budget_detail' not in changed_scope and changed_scope['budget_plan'] == 'water'


def test_choosing_a_budget_in_an_archived_view_does_not_change_the_live_thread(monkeypatch):
    scope = review_scope()
    active = {'result': {'seal': 'live'}, 'forecast_context': {'replay_choice': deepcopy(scope)}}
    archived = {'result': {'seal': 'archive'}, 'forecast_context': {'replay_choice': deepcopy(scope)}}
    session = {'cw_state': active, 'cw_open_analysis': {'state': archived}, 'widget': '현재 예산 한도'}
    monkeypatch.setattr(view, 'st', SimpleNamespace(session_state=session))
    view._remember_forecast_selection(view._budget_identity('archive', scope), 'widget',
                                      {'현재 예산 한도': {'reference': 'cap'}}, explain=True)
    assert active['forecast_context']['replay_choice'] == scope
    assert archived['forecast_context']['replay_choice']['same_budget'] == {'reference': 'cap'}
    assert archived['forecast_context']['replay_choice']['same_budget_detail'] == 'ALL'
    assert archived['result'] == {'seal': 'archive'}
