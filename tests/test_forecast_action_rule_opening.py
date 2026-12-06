from copy import deepcopy

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_action_rule_opening import split_opening
from clicomap.assistant.forecast_action_rule_question import USE_AGREEMENT, resolve
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST
from portfolio_support import resources


OPERATING = ('충남 당진시에서 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
             '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
             '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
             '전날 관측까지, 예산 5억원, Timestral 모형만. '
             '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원')
MIXED = '차량 운행제한은 점예측, 도로 살수는 상한 기준으로 비교해줘'
GOAL = '고농도일 5일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야'
VOTE = '예보 4개 중 2개 이상이 경보를 내면 대응해줘'
ALL_MODELS = 'Timestral·비선형 회귀·선형 회귀·최신 관측 유지 비교'
RULES = {'traffic': 'point', 'water': 'upper'}


def ask(state, text):
    inputs = resources()
    inputs['regions'].append(dict(code='44270', name='충청남도 당진시'))
    return respond(state, text, inputs, today='2026-11-09', use_llm=True, config=object())


def choice(state):
    return state['forecast_context']['replay_choice']


@pytest.mark.parametrize('sentence', [
    f'{OPERATING}. {MIXED}. {GOAL}?',
    f'{OPERATING}, {MIXED}. {GOAL}?',
    f'{GOAL}?\n{OPERATING}\n조치별로 차량 운행제한은 점예측으로 하고 도로 살수는 예측 상한으로 보고 싶어',
    f'{OPERATING}. 차량 운행제한은 점예측만 쓰고 도로 살수는 예측 상한을 써줘. {GOAL}?',
])
def test_separate_operating_fields_rules_and_goal_without_modifying_money(sentence):
    draft, operating = split_opening(sentence)
    assert draft['rules'] == RULES and draft['blocked'] == []
    assert draft['budget']['target'] == 5 and draft['budget']['max_ordinary'] == 12
    assert '55µg/m³ 이상' in operating and '예산 5억원' in operating and '2026-03-01 3억원' in operating
    assert '점예측' not in operating and '최소 예산' not in operating
    quoted = f'{OPERATING}. “{MIXED}”라는 표현을 참고해줘.'
    assert split_opening(quoted) == (None, quoted)


def test_compound_opening_confirms_clock_and_payout_then_matches_the_fixed_reference(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError('The archive and all rules use the provider-independent path')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', unexpected)
    text = f'{OPERATING.replace("전날 관측까지, ", "")}. {MIXED}. {GOAL}?'
    waiting = ask(None, text)
    assert waiting['result'] is None and '전날 관측' in waiting['clarification']['prompt']
    fields = waiting['forecast_context']['replay_fields']
    assert fields['budget_krw'] == 500_000_000
    assert waiting['forecast_context']['replay_action_rule_draft']['rules'] == RULES
    entered = ask(waiting, '전날 관측까지')
    assert entered['result'], entered['clarification']
    assert '마지막 지급액만' in entered['messages'][-1]['content']
    request = entered['result']['document']['policy_replay']['request']
    assert request['actions'][1]['trigger'] == {'operator': 'ge', 'threshold': 55.0}
    assert request['availability']['traffic']['weekdays'] == [0, 1, 2, 3, 4]
    assert request['releases'] == [
        dict(date='2026-01-01', account='shared', amount_krw=200_000_000),
        dict(date='2026-03-01', account='shared', amount_krw=300_000_000),
    ]
    assert entered['result']['adapter_request']['question'] == text
    frozen = deepcopy(entered['result'])
    minimum = ask(entered, CONFIRM_LAST)
    assert minimum['result'] == frozen
    status, data, _ = resolve(frozen['document'], choice(minimum))
    assert status == 'budget' and data['budget']['methods']['custom']['intervals'] == [(200_000_000, 500_000_000)]
    assert not any(data['budget']['methods'][key]['intervals'] for key in ('point', 'upper'))


def test_conflict_reasks_the_affected_action_and_keeps_the_other_rule():
    text = f'{OPERATING}. 차량 운행제한은 상한. {MIXED}.'
    waiting = ask(None, text)
    assert waiting['result'] is None and '차량 운행제한' in waiting['clarification']['prompt']
    draft = waiting['forecast_context']['replay_action_rule_draft']
    assert draft['blocked'] == ['traffic'] and draft['rules'] == {'water': 'upper'}
    result = ask(waiting, '점예측으로')
    assert result['result'], result['clarification']
    assert choice(result)['action_rule_review']['rules'] == RULES
    assert '고농도일 8일, 평상시 5일' in result['messages'][-1]['content']


def test_two_budget_goals_are_confirmed_without_repeating_the_operating_plan():
    alternate = GOAL.replace('5일 이상', '7일 이상')
    text = f'{OPERATING}. {MIXED}. {GOAL}? {alternate}?'
    waiting = ask(None, text)
    assert waiting['result'] is None and waiting['clarification']['choices'] == [GOAL, alternate]
    entered = ask(waiting, '고농도일 7일 이상, 평상시 최대 12일')
    assert entered['result'], entered['clarification']
    assert choice(entered)['action_rule_review']['budget']['target'] == 7
    assert '마지막 지급액만' in entered['messages'][-1]['content']


def test_unknown_to_the_plan_action_is_not_silently_included_or_dropped():
    text = f'{OPERATING}. {MIXED}. 사업장 가동조정은 점예측.'
    waiting = ask(None, text)
    assert waiting['result'] is None
    assert waiting['clarification']['choices'] == ['현재 시행안의 조치만 볼게요']
    entered = ask(waiting, waiting['clarification']['choices'][0])
    assert entered['result'] and choice(entered)['action_rule_review']['rules'] == RULES


def test_opening_keeps_explicit_agreement_with_separate_fields_and_goal():
    text = f'{OPERATING.replace("Timestral 모형만", ALL_MODELS)}. {MIXED}. {VOTE}. {GOAL}?'
    entered = ask(None, text)
    assert entered['result'], entered['clarification']
    assert choice(entered)['previous_choice']['required'] == 2
    confirmed = ask(entered, CONFIRM_LAST)
    status, outcome, _ = resolve(confirmed['result']['document'], choice(confirmed))
    assert status == 'budget' and outcome['result']['required'] == 2
    assert len(outcome['result']['models']) == 4


def test_opening_reconfirms_a_single_forecast_requested_with_an_agreement():
    text = f'{OPERATING.replace("Timestral 모형만", ALL_MODELS)}. Timestral로 {MIXED}. {VOTE}.'
    entered = ask(None, text)
    assert entered['result'], entered['clarification']
    assert '단독 예보와 예보 합의가 함께' in entered['messages'][-1]['content']
    confirmed = ask(entered, USE_AGREEMENT)
    status, outcome, _ = resolve(confirmed['result']['document'], choice(confirmed))
    assert status == 'summary' and outcome['required'] == 2


def test_budget_and_payment_edit_keeps_the_action_rules_and_reconfirms_the_new_payment():
    entered = ask(None, f'{OPERATING}. {MIXED}. {GOAL}?')
    first = ask(entered, CONFIRM_LAST)
    assert choice(first)['action_rule_review']['budget']['confirm_last']
    revised = ask(first, '예산 4억원으로 다시 계산해줘. 분할 지급: 2026-01-01 2억원, 2026-03-01 2억원.')
    assert revised['result'], revised['clarification']
    assert revised['result']['document']['policy_replay']['request']['budget_krw'] == 400_000_000
    scoped = choice(revised)['action_rule_review']
    assert scoped['rules'] == RULES and scoped['budget']['target'] == 5 and not scoped['budget'].get('confirm_last')
    assert '마지막 지급액만' in revised['messages'][-1]['content']
    final = ask(revised, CONFIRM_LAST)
    status, value, _ = resolve(final['result']['document'], choice(final))
    assert status == 'budget' and value['budget']['methods']['custom']['intervals'] == [(200_000_000, 400_000_000)]
