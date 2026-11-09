import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import CONFIRM_LAST, split_combined_budget
from portfolio_support import resources


OPERATING = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일에 대응하는 경우, '
             '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
             '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
             '전날 관측까지, 예산 5억원, 최신 관측 유지 모형만.')
PAYOUTS = '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원'
TARGET = '점예측과 예측 상한 둘 다 고농도일 2일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야'


def ask(state, text):
    return respond(state, text, resources(), today='2026-11-09')


@pytest.mark.parametrize('phrase', (f'{OPERATING} {PAYOUTS}. {TARGET}?', f'{TARGET}? {OPERATING} {PAYOUTS}',
                                     f'{OPERATING} {TARGET}\n{PAYOUTS}'))
def test_mixed_question_keeps_operating_conditions_and_targets(phrase, monkeypatch):
    def provider_not_needed(*args, **kwargs):
        raise AssertionError('Operating input and budget goal use the provider-independent path')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', provider_not_needed)
    result = respond(None, phrase, resources(), today='2026-11-09', use_llm=True, config=object())
    assert result['result'], result['clarification']
    assert result['question'] == phrase
    assert '마지막 지급액만' in result['messages'][-1]['content']
    doc = result['result']['document']
    replay = doc['policy_replay']['request']
    assert (doc['start'], doc['end']) == ('2026-01-01', '2026-04-30')
    assert replay['budget_krw'] == 500_000_000 and replay['rules'] == ['point', 'upper']
    assert [(item['date'], item['amount_krw']) for item in replay['releases']] == [('2026-01-01', 200_000_000), ('2026-03-01', 300_000_000)]
    assert len(replay['actions']) == 2 and len(replay['availability']) == 2
    confirmed = ask(result, CONFIRM_LAST)
    assert confirmed['result'] == result['result']
    budget = confirmed['forecast_context']['replay_choice']
    assert (budget['target'], budget['max_ordinary'], budget['confirm_last']) == (2, 12, True)


def test_conflicting_goals_are_confirmed_with_operating_fields_preserved():
    second = TARGET.replace('2일 이상', '4일 이상')
    result = ask(None, f'{OPERATING} {TARGET}? {second}?')
    assert not result['result'] and result['clarification']['choices'] == [TARGET, second]
    fields = result['forecast_context']['replay_fields']
    assert fields['budget_krw'] == 500_000_000 and fields['window'] == ['2026-01-01', '2026-04-30']
    answer = ask(result, second)
    assert answer['result'], answer['clarification']
    assert answer['forecast_context']['replay_choice']['target'] == 4
    assert answer['result']['document']['policy_replay']['request']['budget_krw'] == 500_000_000


def test_existing_replay_can_amend_operating_budget_and_target_together():
    first = ask(None, f'{OPERATING} {TARGET}?')
    assert first['result'], first['clarification']
    old = first['result']['document']['policy_replay']['request']
    changed = ask(first, f'예산 3억원으로 다시 계산하고, {TARGET.replace("2일 이상", "3일 이상")}?')
    assert changed['result'], changed['clarification']
    assert changed['result']['document']['policy_replay']['request'] == {**old, 'budget_krw':300_000_000}
    assert changed['forecast_context']['replay_choice']['target'] == 3
    assert '따로 알려' not in changed['messages'][-1]['content']


def test_unsupported_operating_condition_is_not_erased_by_goal_extraction():
    result = ask(None, f'{OPERATING} {TARGET}? 다만 공휴일 제외.')
    assert not result['result'] and '추가 일정' in result['clarification']['prompt']
    scope = result['forecast_context']['replay_budget_draft']
    assert scope['target'] == 2 and scope['max_ordinary'] == 12
    quoted = f'{OPERATING} “{TARGET}?”라는 표현의 뜻을 설명해줘.'
    assert split_combined_budget(quoted) == (None, quoted, [])


def test_compound_goal_retains_disjoint_action_dates():
    dates = '도로 살수 운영일: 2026-01-03~2026-01-10, 2026-03-07~2026-03-14'
    result = ask(None, f'{OPERATING} {TARGET}? {dates}.')
    assert result['result'], result['clarification']
    doc = result['result']['document']
    water = doc['policy_replay']['request']['availability']['water']
    assert water['weekdays'] == [5, 6]
    assert water['windows'] == [['2026-01-03', '2026-01-10'], ['2026-03-07', '2026-03-14']]
    assert (doc['start'], doc['end']) == ('2026-01-01', '2026-04-30')
