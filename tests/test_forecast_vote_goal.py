from copy import deepcopy

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_question import OPEN as ACTION_OPEN, resolve as resolve_action
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from clicomap.assistant.forecast_vote_question import resolve, split_opening
from clicomap.reporting.forecast_vote_budget import AGREEMENT
from portfolio_support import resources


OPERATING = ('충남 당진시에서 2025년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
             '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
             '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
             '전날 관측까지, 예산 5억원, Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교. '
             '분할 지급: 2025-01-01 2억원, 2025-03-01 3억원. 예측 상한 기준')
VOTE = '예보 4개 중 2개 이상이 경보를 내면 대응해줘'
GOAL = '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야'
EPISODE_GOAL = 'Timestral 단독과 비교해서 고농도 지속일 3회 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야'


@pytest.mark.parametrize('question', [f'{OPERATING}. {VOTE}. {GOAL}?',
                                    f'{OPERATING}. {GOAL}? {VOTE}.',
                                    f'{OPERATING}\n{VOTE}\n{GOAL}'])
def test_opening_preserves_each_intention(question):
    scope, operating = split_opening(question)
    assert operating == OPERATING
    assert (scope['required'], scope['total']) == (2, 4)
    budget = scope['vote_budget']
    assert (budget['mode'], budget['target'], budget['max_ordinary']) == ('minimum', 5, 12)


@pytest.mark.parametrize('extra', [VOTE.replace('2개 이상', '3개 이상'), GOAL.replace('5일 이상', '7일 이상')])
def test_two_explicit_conditions_for_the_same_field_require_confirmation(extra):
    scope, operating = split_opening(f'{OPERATING}. {extra}. {VOTE}. {GOAL}?')
    assert scope == {'recheck': True}
    assert operating is None


@pytest.mark.parametrize('question', [f'{OPERATING}. {VOTE}. {EPISODE_GOAL}?',
                                    f'{OPERATING}. {EPISODE_GOAL}? {VOTE}.',
                                    f'{OPERATING}\n{VOTE}\n{EPISODE_GOAL}',
                                    f'{OPERATING}, {VOTE} 이때 {EPISODE_GOAL}?'])
def test_opening_keeps_episode_goal_and_the_explicit_comparator(question):
    scope, operating = split_opening(question)
    assert operating == OPERATING
    assert (scope['required'], scope['total'], scope['reference_model']) == (2, 4, 'timestral_pm')
    goal = scope['vote_episode_goal']
    assert (goal['measure'], goal['target'], goal['max_ordinary']) == ('continued', 3, 12)


@pytest.mark.parametrize('extra', [VOTE.replace('2개 이상', '3개 이상'), GOAL, EPISODE_GOAL.replace('지속일 3회', '첫날 2회')])
def test_opening_does_not_drop_an_earlier_budget_or_agreement(extra):
    scope, operating = split_opening(f'{OPERATING}. {extra}. {VOTE}. {EPISODE_GOAL}?')
    assert scope == {'recheck': True} and operating is None


def test_compound_vote_and_goal_persist_through_clock_and_payout_confirmation(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))

    def unexpected(*args, **kwargs):
        raise AssertionError('The grounded request uses the local path')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, question):
        return respond(state, question, inputs, today='2026-11-09', use_llm=True, config=object())

    opening = f'{OPERATING.replace("전날 관측까지, ", "")}. {VOTE}. {GOAL}?'
    pending = ask(None, opening)
    assert pending['result'] is None and '관측' in pending['clarification']['prompt']
    assert pending['forecast_context']['replay_vote_draft']['vote_budget']['target'] == 5
    entered = ask(pending, '전날 관측까지')
    assert '마지막 지급액만' in entered['messages'][-1]['content']
    frozen = deepcopy(entered['result'])
    confirmed = ask(entered, CONFIRM_LAST)
    assert confirmed['result'] == frozen
    assert '284,000,000원' in confirmed['messages'][-1]['content']
    status, value, _ = resolve(frozen['document'], confirmed['forecast_context']['replay_choice'])
    assert status == 'budget'
    assert value['comparison']['methods'][AGREEMENT]['intervals'] == [
        (284_000_000, 287_999_999), (296_000_000, 347_999_999)]
    assert (value['comparison']['target'], value['comparison']['max_ordinary']) == (5, 12)


def test_episode_opening_retains_all_fields_while_the_user_completes_the_goal(monkeypatch):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))

    def unexpected(*args, **kwargs):
        raise AssertionError('An already recognized question must stay on the local path')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)

    def ask(state, question):
        return respond(state, question, inputs, today='2026-11-09', use_llm=True, config=object())

    operating = OPERATING.replace('전날 관측까지, ', '')
    goal = EPISODE_GOAL.replace('지속일 3회 이상 ', '지속일 ')
    opening = f'{operating}, {VOTE} 이때 {goal}?'
    pending = ask(None, opening)
    assert pending['result'] is None and '관측' in pending['clarification']['prompt']
    assert pending['forecast_context']['replay_vote_draft']['vote_episode_goal']['max_ordinary'] == 12
    entered = ask(pending, '전날 관측까지')
    assert '몇 회' in entered['messages'][-1]['content']
    frozen = deepcopy(entered['result'])
    assert frozen['adapter_request']['question'] == opening
    assert frozen['document']['policy_replay']['request']['budget_krw'] == 500_000_000
    target = ask(entered, '3회')
    assert '마지막 지급액만' in target['messages'][-1]['content']
    confirmed = ask(target, CONFIRM_LAST)
    assert confirmed['result'] == frozen and confirmed['revision'] == entered['revision']
    status, value, _ = resolve(frozen['document'], confirmed['forecast_context']['replay_choice'])
    assert status == 'episode_goal'
    assert value['minimum']['common_intervals'] == [(284_000_000, 287_999_999), (296_000_000, 347_999_999)]
    assert '284,000,000원' in confirmed['messages'][-1]['content']
    early_target = ask(pending, '3회')
    assert early_target['result'] is None and '관측' in early_target['clarification']['prompt']
    assert early_target['forecast_context']['replay_vote_draft']['vote_episode_goal']['target'] == 3
    late_clock = ask(early_target, '전날 관측까지')
    assert '마지막 지급액만' in late_clock['messages'][-1]['content']
    revised = ask(confirmed, '예산 4억원으로 다시 계산해줘. 분할 지급: 2025-01-01 2억원, 2025-03-01 2억원.')
    assert revised['result']['document']['policy_replay']['request']['budget_krw'] == 400_000_000
    assert '마지막 지급액만' in revised['messages'][-1]['content']
    recalculated = ask(revised, CONFIRM_LAST)
    status, value, _ = resolve(recalculated['result']['document'], recalculated['forecast_context']['replay_choice'])
    assert status == 'episode_goal' and value['minimum']['upper'] == 400_000_000
    assert (value['minimum']['measure'], value['minimum']['target'], value['minimum']['max_ordinary']) == ('continued', 3, 12)
    action = ask(recalculated, ACTION_OPEN)
    assert '차량 운행제한' in action['messages'][-1]['content']
    action = ask(action, '차량 운행제한은 예측 상한, 도로 살수는 예상값으로 비교해줘')
    action_scope = action['forecast_context']['replay_choice']
    status, value, _ = resolve_action(recalculated['result']['document'], action_scope)
    saved = recalculated['result']['document']['policy_replay']['request']
    assert status == 'summary' and set(value['models']) == set(saved['models'])
    assert value['required'] == 2

    mixed = ask(None, f'{OPERATING}. 차량 운행제한은 예측 상한, 도로 살수는 예상값. {VOTE}. {EPISODE_GOAL}?')
    assert mixed['result'] is None and '조치에 같은 예보 합의 기준' in mixed['clarification']['prompt']
